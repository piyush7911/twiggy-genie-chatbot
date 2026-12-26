from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    model_validator,
)

CENTRES = {
    "Bengaluru": (12.961940, 77.595915),
    "Mumbai": (19.052700, 72.871245),
    "Delhi": (28.622730, 77.215905),
    "Hyderabad": (17.381755, 78.458080),
    "Pune": (18.512070, 73.869630),
    "Chennai": (13.063035, 80.266845),
}
# The original API value "nonveg" means all foods. Keep existing profiles compatible.
DIETS = {
    "nonveg": frozenset({"veg", "egg", "nonveg"}),
    "nonveg_only": frozenset({"nonveg"}),
    "eggetarian": frozenset({"veg", "egg"}),
    "veg": frozenset({"veg"}),
    "jain": frozenset({"veg"}),
    "incompatible": frozenset(),
}


def intersect_diets(left: str, right: str) -> str:
    if not DIETS[left].intersection(DIETS[right]):
        return "incompatible"
    if "jain" in (left, right):
        return "jain"
    return left if DIETS[left] <= DIETS[right] else right


ALLERGENS = {"egg", "soy", "shellfish", "gluten", "peanut", "dairy", "tree_nut"}


def city_name(value):
    names = {city.lower(): city for city in CENTRES}
    names.update(
        bangalore="Bengaluru",
        bombay="Mumbai",
        madras="Chennai",
        **{"new delhi": "Delhi"},
    )
    if not isinstance(value, str) or value.strip().lower() not in names:
        raise ValueError("Unknown city")
    return names[value.strip().lower()]


def normalize(values):
    if not isinstance(values, list) or not all(isinstance(x, str) for x in values):
        raise ValueError("Expected allergen list")
    result = set()
    aliases = {
        "peanuts": "peanut",
        "groundnuts": "peanut",
        "groundnut": "peanut",
        "moongphali": "peanut",
        "singdana": "peanut",
        "tree_nuts": "tree_nut",
        "eggs": "egg",
        "milk": "dairy",
        "soya": "soy",
    }
    for raw in values:
        name = raw.strip().lower().replace(" ", "_")
        if name in ("nut", "nuts"):
            result.update(["tree_nut", "peanut"])
        else:
            result.add(aliases.get(name, name))
    if result - ALLERGENS:
        raise ValueError("Unknown allergen")
    return sorted(result)


City = Annotated[str, BeforeValidator(city_name)]
Allergens = Annotated[list[str], BeforeValidator(normalize)]
Diet = Literal["veg", "jain", "eggetarian", "nonveg", "nonveg_only"]
Money = Annotated[int, Field(strict=True, ge=0, le=10000000)]
Quantity = Annotated[int, Field(strict=True, ge=1, le=50)]
Key = Annotated[str, Field(min_length=1, max_length=128)]
Spice = Annotated[int, Field(ge=0, le=5)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_max_length=256)


class Profile(Contract):
    city: City
    diet: Diet
    allergens: Allergens
    budget: Money = 500
    address: str | None = Field(None, min_length=1, max_length=200)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    liked_cuisines: list[str] = Field(default_factory=list, max_length=12)
    likes: list[str] = Field(default_factory=list, max_length=20)
    dislikes: list[str] = Field(default_factory=list, max_length=20)
    favorite_restaurants: list[str] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def check_pin(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Incomplete location")
        return self


class Limits(Contract):
    diet: Diet | None = None
    exclude_allergens: Allergens = []
    max_total: Money | None = None
    strict_under: bool = False
    max_eta_minutes: int | None = Field(None, ge=0)
    deliver_by: AwareDatetime | None = None
    min_spice: Spice = 0
    max_spice: Spice = 5

    @model_validator(mode="after")
    def validate_bounds(self):
        if self.min_spice > self.max_spice or (self.strict_under and self.max_total is None):
            raise ValueError("Invalid limits")
        return self


class Diner(Contract):
    diet: Diet = "nonveg"
    require_type: Literal["veg", "egg", "nonveg"] | None = None
    family: str = ""
    quantity: Quantity = 1
    max_total: Money | None = None
    exclude_allergens: Allergens = []
    dish_id: Key | None = None


class MealSpec(Contract):
    slots: list[Diner] = Field(min_length=1, max_length=6)
    distinct: bool = False
    objective: Literal["cheapest", "fastest"] = "cheapest"
    max_total: Money | None = None
    restaurant_id: Key | None = None


class Page(Contract):
    query: str = ""
    constraints: Limits | None = None
    cursor: str = Field("0", pattern=r"^[0-9]{1,4}$")
    limit: int = Field(25, ge=1, le=25)


class Discovery(Page):
    match_on: Literal["auto", "dish", "restaurant", "cuisine"] = "auto"
    sort_by: Literal["price", "eta", "rating"] | None = None
    city: City | None = None
    cuisine: str = ""
    veg: bool = False
    min_rating: float = Field(0, ge=0, le=5)
    max_price: int | None = Field(None, ge=0)
    quantity: int = Field(1, ge=1, le=50)


class Search(Discovery):
    meal: MealSpec | None = None
    propose: MealSpec | None = None
    time_aware: bool = False

    @model_validator(mode="after")
    def check_plan(self):
        if self.meal and self.propose:
            raise ValueError("Specify one plan")
        if (self.meal or self.propose) and (
            self.query or self.quantity != 1 or self.cursor != "0"
        ):
            raise ValueError("Put meal quantities and dish names in slots")
        return self


class Menu(Page):
    restaurant_id: Key


class Write(Contract):
    request_id: Key | None = None


class Preview(Write):
    expected_version: int | None = Field(None, ge=0)
    cart_id: Key | None = None
    constraints: Limits | None = None


class Edit(Contract):
    operation: Literal["add", "set", "remove", "swap"] = "add"
    dish_id: Key
    quantity: Quantity = 1
    replace_dish_id: Key | None = None

    @model_validator(mode="after")
    def valid_source(self):
        if (self.operation == "swap") != bool(
            self.replace_dish_id
        ) or self.dish_id == self.replace_dish_id:
            raise ValueError("Invalid replacement")
        if self.operation == "remove" and self.quantity != 1:
            raise ValueError("Remove takes no quantity")
        return self


class Change(Preview):
    operation: Literal[
        "add", "set", "remove", "swap", "patch", "replace_cart", "restrict", "undo"
    ] = "add"
    dish_id: Key | None = None
    restaurant_id: Key | None = None
    quantity: Quantity = 1
    replace_dish_id: Key | None = None
    edits: list[Edit] = Field(default_factory=list, max_length=8)
    acknowledge_switch: bool = False
    change_id: Key | None = None

    proposal_id: Key | None = None
    safety_review: bool = False

    @model_validator(mode="after")
    def valid_operation(self):
        op = self.operation
        simple = op in {"add", "remove", "swap", "set"}
        if simple != bool(self.dish_id) or (op == "swap") != bool(self.replace_dish_id):
            raise ValueError("Invalid line fields")
        if op == "swap" and self.dish_id == self.replace_dish_id:
            raise ValueError("Same dish")
        if op == "remove" and self.quantity != 1:
            raise ValueError("Remove takes no quantity")
        if not simple and self.quantity != 1:
            raise ValueError("Unexpected quantity")
        if (op == "undo") != bool(self.change_id):
            raise ValueError("Missing or unexpected change")
        if self.acknowledge_switch != (op == "replace_cart"):
            raise ValueError("Invalid switch")
        if (op in ("patch", "replace_cart")) != (bool(self.edits) or bool(self.proposal_id)):
            raise ValueError("Invalid edits")
        if (self.proposal_id and self.edits) or (op == "replace_cart" and not self.proposal_id):
            raise ValueError("A replacement requires a proposal")
        if self.proposal_id and (self.constraints or self.expected_version is None):
            raise ValueError("Proposal requires its original version")
        touched = [key for e in self.edits for key in (e.dish_id, e.replace_dish_id) if key]
        if len(touched) != len(set(touched)):
            raise ValueError("Duplicate edits")
        if self.safety_review and op != "restrict":
            raise ValueError("Invalid safety review")
        if op == "restrict" and not self.constraints:
            raise ValueError("Missing limits")
        return self


class View(Contract):
    previous_weekday: int | None = Field(None, ge=0, le=6)
    include_usual: bool = False


class Place(Write):
    confirmation_id: Key
    challenge_id: Key | None = None


class Track(Contract):
    order_id: Key | None = None
    confirmation_id: Key | None = None


class Cancel(Write):
    order_id: Key


class RestaurantInfo(Contract):
    id: str
    name: str
    city: City
    cuisine: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int


class DishInfo(Contract):
    id: str
    restaurant_id: str
    name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: Spice
    allergens: Allergens
    unit_paise: int
    prep_minutes: int
    rating: float
    eta_minutes: int


class RestaurantMatch(RestaurantInfo):
    dishes: list[DishInfo]


class Line(DishInfo):
    quantity: Quantity
    amount_paise: int


class Cart(Contract):
    cart_id: str
    version: int
    restaurant: RestaurantInfo | None
    lines: list[Line]
    quantity: int
    total_paise: int
    currency: Literal["INR"]
    constraints: dict
    eta_minutes: int | None
    destination: City
    approximate: bool
    allocations: list[dict] = []


class MealProposal(Contract):
    proposal_id: str
    expires_at: AwareDatetime
    previous_total_paise: int
    cart: Cart
    requires_switch: bool


class Matches(Contract):
    proposals: list[MealProposal] = []
    exhaustive: bool = True
    meal_period: str | None = None
    recommendations: list[dict] = []
    restaurants: list[RestaurantMatch]
    next_cursor: str | None = None
    empty_reason: str | None = None


class MenuResult(Contract):
    restaurant: RestaurantInfo
    dishes: list[DishInfo]
    next_cursor: str | None = None


class Basket(Contract):
    usual: list[dict] = []
    previous_orders: list[dict] = []
    cart: Cart
    blocking_reasons: list[str]
    changed: bool = False
    change_id: str | None = None


class Reviewed(Contract):
    confirmation_id: str
    expires_at: AwareDatetime
    quote: Cart
    requires_second_confirmation: bool


class Placement(Contract):
    status: Literal["PLACED", "SECOND_CONFIRMATION_REQUIRED"]
    challenge_id: str | None = None
    quote: Cart | None = None
    order_id: str | None = None
    total_paise: int | None = None
    eta_minutes: int | None = None
    currency: Literal["INR"] = "INR"


class Tracking(Contract):
    total_paise: int
    currency: Literal["INR"] = "INR"
    order_id: str
    status: str
    timeline: list[dict]
    eta_minutes: int
    updated_at: AwareDatetime


class Cancelled(Contract):
    order_id: str
    status: Literal["CANCELLED"]
    changed: bool
