from hashlib import sha256

from app.auth.security import authenticate
from app.db.models import Receipt
from app.db.session import sessions

from . import contracts as c
from .cart import change, inspect_cart
from .catalog import discover
from .errors import require
from .meals import plan_meal
from .memory import previous_orders, suggestions
from .orders import lookup, place, preview

TOOLS = {
    "search_restaurants": (c.Search, c.Matches),
    "get_menu": (c.Menu, c.MenuResult),
    "add_to_cart": (c.Change, c.Basket),
    "view_cart": (c.View, c.Basket),
    "preview_order": (c.Preview, c.Reviewed),
    "place_order": (c.Place, c.Placement),
    "track_order": (c.Track, c.Tracking),
    "cancel_order": (c.Cancel, c.Cancelled),
}


async def dispatch(db, user, args, channel):
    match args:
        case c.Search() if args.meal or args.propose:
            return await plan_meal(db, user, args)
        case c.Search() | c.Menu():
            return await discover(db, user, args, compact=channel.startswith("genie:"))
        case c.Change():
            return await change(db, user, args)
        case c.View():
            result = await inspect_cart(db, user, user.cart)
            if args.previous_weekday is not None:
                result["previous_orders"] = await previous_orders(
                    db, user, args.previous_weekday
                )
            if args.include_usual:
                result["usual"] = await suggestions(db, user, result)
            return result
        case c.Preview():
            return await preview(db, user, args, channel)
        case c.Place():
            return await place(db, user, args, channel)
        case c.Track():
            return await lookup(db, user, args)
        case c.Cancel():
            return await lookup(db, user, args, True)
        case _:
            raise TypeError("Unsupported command")


async def execute(key, name, args):
    input_type, output_type = TOOLS[name]
    args = input_type.model_validate(args)
    async with sessions.begin() as db:
        user, cred = await authenticate(
            db,
            key,
            lock=not isinstance(args, (c.Menu, c.View))
            and (not isinstance(args, c.Search) or bool(args.meal or args.propose)),
        )
        channel = cred.id
        if cred.kind == "session":
            require(name not in ("place_order", "cancel_order"), "USE_CHAT_APPROVAL", 403)
        if cred.kind == "genie":
            state = user.conversation
            require(state.get("active") == cred.id, "TURN_EXPIRED")
            channel = "genie:" + state["id"]
            if isinstance(args, (c.Change, c.Preview)):
                require(args.expected_version is not None, "STALE_CART")
            if isinstance(args, (c.Place, c.Cancel)) or (
                isinstance(args, c.Change) and args.proposal_id
            ):
                require(state.get("grant") == args.model_dump(), "APPROVAL_REQUIRED")
                user.conversation = {**state, "grant": None}
        request_id = getattr(args, "request_id", None)
        if request_id:
            receipt_key = channel + ":" + request_id
            fingerprint = sha256((name + args.model_dump_json()).encode()).hexdigest()
            receipt = await db.get(Receipt, (user.id, receipt_key))
            if receipt:
                require(receipt.fingerprint == fingerprint, "REQUEST_ID_REUSED")
                return output_type.model_validate(receipt.result)
        result = output_type.model_validate(await dispatch(db, user, args, channel))
        # Persist the receipt with the order even if the stream disconnects before delivery.
        if cred.kind == "genie" and isinstance(result, c.Placement) and result.order_id:
            user.conversation = {
                **user.conversation,
                "order_id": result.order_id,
                "prompt": None,
                "decision": None,
                "choices": [],
                "reply": {"status": "PLACED", "order_id": result.order_id},
            }
        if request_id:
            db.add(
                Receipt(
                    owner=user.id,
                    key=receipt_key,
                    fingerprint=fingerprint,
                    result=result.model_dump(mode="json"),
                )
            )
        return result
