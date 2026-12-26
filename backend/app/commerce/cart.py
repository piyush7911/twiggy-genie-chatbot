import time

from app.db.models import identifier
from app.db.session import emit

from .catalog import effective, load_catalog, tighten, violation
from .contracts import Edit, Limits
from .errors import require
from .rules import scoped_cart_violations


def empty_cart():
    return dict(cart_id=identifier(), version=0, lines={}, limits={})


def check_version(cart, args):
    require(args.cart_id is None or args.cart_id == cart["cart_id"], "STALE_CART")
    require(
        args.expected_version is None or args.expected_version == cart["version"],
        "STALE_CART",
    )


async def inspect_cart(db, user, cart, extra=None, spiced=()):
    policy = effective(user.profile, tighten(cart["limits"], extra))
    stores, dishes = await load_catalog(db, user.profile, list(cart["lines"]))
    require(len(dishes) == len(cart["lines"]), "UNKNOWN_DISH", 404)
    require(len(stores) <= 1, "RESTAURANT_SWITCH_REQUIRED")
    store = next(iter(stores.values()), None)
    reasons = set()
    if cart.get("safety_review"):
        reasons.add("SAFETY_REVIEW_REQUIRED")
    for allocation in cart.get("allocations", []):
        dish = dishes[allocation["dish_id"]]
        if allocation.get("require_type") and allocation["require_type"] != dish["veg_type"]:
            reasons.add("DIET_CONFLICT")
        local = tighten(
            policy, Limits(diet=allocation["diet"], max_total=allocation.get("max_total"))
        )
        if reason := violation(store, dish, allocation["quantity"], local):
            reasons.add(reason)
    lines = []
    for key, quantity in sorted(cart["lines"].items()):
        dish = dishes[key]
        reason = violation(store, dish, quantity, policy, extra if key in spiced else None)
        if reason:
            reasons.add(reason)
        lines.append(
            {
                **dish,
                "quantity": quantity,
                "amount_paise": quantity * dish["unit_paise"],
            }
        )
    total = sum(row["amount_paise"] for row in lines)
    if lines and total > policy["cap_paise"]:
        reasons.add("BUDGET_EXCEEDED")
    reasons.update(
        scoped_cart_violations(stores, dishes, cart["lines"], policy.get("rules") or [])
    )
    view = dict(
        cart_id=cart["cart_id"],
        version=cart["version"],
        restaurant=store,
        lines=lines,
        quantity=sum(cart["lines"].values()),
        total_paise=total,
        currency="INR",
        constraints={k: v for k, v in policy.items() if k != "guest_exclusions"},
        eta_minutes=max((row["eta_minutes"] for row in lines), default=None),
        destination=user.profile["city"],
        allocations=[
            {k: v for k, v in a.items() if k != "diet" or isinstance(a["slot"], int)}
            for a in cart.get("allocations", [])
        ],
        approximate=user.profile.get("lat") is None,
    )
    return dict(cart=view, blocking_reasons=sorted(reasons))


def apply_edit(lines, edit):
    key = edit.dish_id
    if edit.operation == "remove":
        require(key in lines, "LINE_NOT_FOUND")
        del lines[key]
        return
    if edit.operation == "swap":
        require(edit.replace_dish_id in lines, "LINE_NOT_FOUND")
        previous = lines.pop(edit.replace_dish_id)
        if "quantity" not in edit.model_fields_set:
            edit = edit.model_copy(update={"quantity": previous})
    lines[key] = edit.quantity + (0 if edit.operation == "set" else lines.get(key, 0))
    require(lines[key] <= 50, "QUANTITY_EXCEEDED")


async def change(db, user, args):
    old = user.cart
    check_version(old, args)
    lines = old["lines"].copy()
    op = args.operation
    edits = args.edits
    snapshot = None
    limits = tighten(old["limits"], args.constraints)
    require(limits.get("diet") != "incompatible", "DIET_CONFLICT")
    allocations = old.get("allocations", [])
    if args.proposal_id:
        from .meals import resolve

        snapshot = await resolve(db, user, args)
        lines = snapshot["lines"]
        limits = snapshot["limits"]
        allocations = snapshot["allocations"]
    elif op == "restrict":
        require(args.constraints and not edits and not args.dish_id)
    elif op == "undo":
        require(args.change_id and args.change_id == old.get("change_id"), "STALE_CHANGE")
        require(
            args.expected_version is not None and old.get("undo_until", 0) > time.time(),
            "STALE_CHANGE",
        )
        lines = old["previous"]
        allocations = old.get("previous_allocations", [])
    elif op == "patch":
        require(edits)
    else:
        require(args.dish_id and not edits)
        edits = [
            Edit(
                operation=op,
                dish_id=args.dish_id,
                **({"quantity": args.quantity} if "quantity" in args.model_fields_set else {}),
                replace_dish_id=args.replace_dish_id,
            )
        ]
    for edit in edits:
        if (
            allocations
            and len(allocations) == 1
            and allocations[0]["diet"] == "nonveg"
            and allocations[0].get("max_total") is None
            and not allocations[0].get("require_type")
            and isinstance(allocations[0]["slot"], int)
        ):
            allocations = []
        if allocations:
            require(edit.operation == "remove", "REPLAN_REQUIRED")
            allocations = [a for a in allocations if a["dish_id"] != edit.dish_id]
        apply_edit(lines, edit)
    reversible = op not in ("restrict", "undo")

    new = dict(
        cart_id=old["cart_id"],
        profile_version=old.get("profile_version", 0),
        version=old["version"] + 1,
        limits=limits,
        allocations=allocations,
        previous_allocations=old.get("allocations", []),
        safety_review=args.safety_review or old.get("safety_review", False),
        undo_until=time.time() + 900 if reversible else 0,
        lines=lines,
        previous=old["lines"],
        change_id=identifier() if reversible else None,
    )
    result = await inspect_cart(db, user, new, args.constraints, {e.dish_id for e in edits})
    if snapshot:
        require(
            {**result["cart"], "version": old["version"]} == snapshot["cart"], "STALE_PROPOSAL"
        )
    store = result["cart"]["restaurant"]
    if store and args.restaurant_id:
        require(store["id"] == args.restaurant_id, "RESTAURANT_MISMATCH")
    if store and old.get("restaurant_id") and op not in ("replace_cart", "undo"):
        require(store["id"] == old["restaurant_id"], "RESTAURANT_SWITCH_REQUIRED")
    new["restaurant_id"] = store["id"] if store else None
    reducing = (
        all(q <= old["lines"].get(k, 0) for k, q in lines.items()) and lines != old["lines"]
    )
    if result["blocking_reasons"] and op != "restrict" and not reducing:
        require(False, result["blocking_reasons"][0])
    user.cart = new
    user.preview = None
    emit(db, user, "cart.updated", version=new["version"])
    return {**result, "changed": True, "change_id": new["change_id"]}
