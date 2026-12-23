import json, math, os, secrets, hashlib, time
import psycopg
from psycopg_pool import ConnectionPool
from datetime import datetime, timezone, timedelta
from pydantic import BaseModel
from mcp.server.fastmcp import FastMCP, Context
from starlette.responses import JSONResponse

load = lambda n: json.load(open(f"{n}.json"))
RESTS = {r["id"]: r for r in load("restaurants")}
DISHES = {d["id"]: d for d in load("dishes")}
ALLERGENS = {a for d in DISHES.values() for a in d["allergens"]}
DIETS = {"veg", "jain", "eggetarian", "nonveg"}
pool = ConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=4, open=True,
                      check=ConnectionPool.check_connection,  # Neon drops idle connections
                      kwargs={"autocommit": True, "prepare_threshold": None})
def q(sql, args=()):
    with pool.connection() as c:
        return c.execute(sql, args)
for table in [
    "users(id serial primary key, email text unique, pw text, token text, profile text)",
    "cart(uid int, dish text, qty int, primary key(uid,dish))",
    "confirms(id text primary key, uid int, cart text, total int, expires double precision)",
    "orders(id serial primary key, uid int, items text, total int, placed double precision, cancelled int default 0)",
]:
    q("create table if not exists " + table)
sha = lambda s: hashlib.sha256(s.encode()).hexdigest()

# ---------- profile and guardrails ----------
def clean_profile(p):
    diet = str(p.get("diet", "")).lower().replace("-", "")
    if diet not in DIETS: raise ValueError("diet must be veg, jain, eggetarian or nonveg")
    al = set()
    for a in p.get("allergens", []):
        a = a.lower().strip().replace(" ", "_")
        if a == "nuts": al |= {"peanut", "tree_nut"}; continue
        if a not in ALLERGENS and a.rstrip("s") in ALLERGENS: a = a.rstrip("s")
        if a not in ALLERGENS: raise ValueError(f"unknown allergen {a}; use {sorted(ALLERGENS)}")
        al.add(a)
    city = next((r["city"] for r in RESTS.values() if r["city"].lower() == str(p.get("city", "")).lower()), None)
    if not city: raise ValueError("unknown city")
    here = [r for r in RESTS.values() if r["city"] == city]
    return {"diet": diet, "allergens": sorted(al), "city": city, "budget": int(p.get("budget", 500)),
            "address": str(p.get("address", "")),
            "lat": float(p.get("lat") or sum(r["lat"] for r in here) / len(here)),
            "lng": float(p.get("lng") or sum(r["lng"] for r in here) / len(here))}

def blocked(u, d):
    """Why this user must not get this dish, or None. Every path uses this."""
    if set(d["allergens"]) & set(u["allergens"]): return "contains your allergen"
    ok = {"veg": d["veg_type"] == "veg", "jain": d["veg_type"] == "veg" and d["jain_friendly"],
          "eggetarian": d["veg_type"] != "nonveg", "nonveg": True}[u["diet"]]
    if not ok: return f"breaks your {u['diet']} diet"
    if RESTS[d["restaurant_id"]]["city"] != u["city"]: return "not in your city"

def is_open(r):
    now = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%H:%M")
    a, b = r["open_hours"].split("-")
    inside = a <= now < b if a < b else (now >= a or now < b)
    return r["is_open"] and inside

def eta(u, r, prep):
    p1, p2 = math.radians(u["lat"]), math.radians(r["lat"])
    h = math.sin((p2-p1)/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(math.radians(r["lng"]-u["lng"])/2)**2
    return prep + math.ceil(12742 * math.asin(math.sqrt(h)) / 25 * 60)  # 25 km/h

def register(email, password, profile):
    token, salt = secrets.token_urlsafe(32), secrets.token_hex(8)
    pw = salt + ":" + hashlib.scrypt(password.encode(), salt=salt.encode(), n=2**14, r=8, p=1).hex()
    q("insert into users(email,pw,token,profile) values(%s,%s,%s,%s)",
               (email, pw, sha(token), json.dumps(clean_profile(profile))))
    return token

def auth(header):
    row = q("select id,profile from users where token=%s", (sha(header.removeprefix("Bearer ").strip()),)).fetchone()
    if not row: raise ValueError("missing or invalid bearer token")
    return row[0], json.loads(row[1])

# ---------- commerce ----------
def search(u, query="", cuisine="", max_price=0, min_rating=0.0, max_eta=0, min_spice=0, max_spice=5, limit=10):
    out = []
    for d in DISHES.values():
        r = RESTS[d["restaurant_id"]]
        if blocked(u, d) or not is_open(r): continue
        e = eta(u, r, d["prep_minutes"])
        if (query.lower() not in (d["name"] + " " + r["name"]).lower()
            or (cuisine and cuisine.lower() != r["cuisine"].lower())
            or (max_price and d["price"] > max_price) or d["rating"] < min_rating
            or (max_eta and e > max_eta) or not min_spice <= d["spice_level"] <= max_spice): continue
        out.append({**d, "restaurant": r["name"], "eta_minutes": e})
    return sorted(out, key=lambda d: (-d["rating"], d["price"]))[:limit]

def lines(uid):
    return q("select dish,qty from cart where uid=%s order by dish", (uid,)).fetchall()

class Item(BaseModel):
    dish_id: str
    name: str
    quantity: int
    price: int
class Cart(BaseModel):
    items: list[Item]
    total: int
class Preview(Cart):
    confirmation_id: str
    eta_minutes: int
    over_budget: bool
    needs_large_order_confirmation: bool
class Order(BaseModel):
    order_id: int
    status: str
    total: int

def view(uid):
    items = [Item(dish_id=i, name=DISHES[i]["name"], quantity=q, price=DISHES[i]["price"]) for i, q in lines(uid)]
    return Cart(items=items, total=sum(i.price * i.quantity for i in items))

def order_view(uid, oid):
    row = q("select total,placed,cancelled from orders where id=%s and uid=%s", (oid, uid)).fetchone()
    if not row: raise ValueError("order not found")
    step = min(int((time.time() - row[1]) // 60), 4)  # simulator: one stage per minute
    status = "CANCELLED" if row[2] else ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"][step]
    return Order(order_id=oid, status=status, total=row[0])

# ---------- MCP ----------
mcp = FastMCP("twiggy", host="0.0.0.0", stateless_http=True, json_response=True)
def me(ctx: Context): return auth(ctx.request_context.request.headers.get("authorization", ""))

@mcp.tool()
def search_restaurants(ctx: Context, query: str = "", cuisine: str = "", max_price: int = 0, min_rating: float = 0,
                       max_eta: int = 0, min_spice: int = 0, max_spice: int = 5) -> list[dict]:
    """Search open restaurants' dishes that are safe for this user. 0 means no limit."""
    return search(me(ctx)[1], query, cuisine, max_price, min_rating, max_eta, min_spice, max_spice)

@mcp.tool()
def get_menu(ctx: Context, restaurant_id: str) -> list[dict]:
    """Safe dishes at one restaurant."""
    u = me(ctx)[1]
    return [d for d in DISHES.values() if d["restaurant_id"] == restaurant_id and not blocked(u, d)]

@mcp.tool()
def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1) -> Cart:
    """Set a dish's quantity in the cart. 0 removes it. One restaurant per cart."""
    uid, u = me(ctx)
    d = DISHES.get(dish_id)
    if not d or not 0 <= quantity <= 50: raise ValueError("bad dish id or quantity")
    if quantity:
        if why := blocked(u, d): raise ValueError(f"refused: {d['name']} {why}")
        if not is_open(RESTS[d["restaurant_id"]]): raise ValueError("restaurant is closed")
        if any(DISHES[i]["restaurant_id"] != d["restaurant_id"] for i, _ in lines(uid)):
            raise ValueError("cart has another restaurant's dishes; set those to 0 first")
        q("insert into cart values(%s,%s,%s) on conflict (uid,dish) do update set qty=excluded.qty", (uid, dish_id, quantity))
    else: q("delete from cart where uid=%s and dish=%s", (uid, dish_id))
    return view(uid)

@mcp.tool()
def view_cart(ctx: Context) -> Cart:
    """Show the cart."""
    return view(me(ctx)[0])

def validate(uid, u):
    if not lines(uid): raise ValueError("cart is empty")
    for i, _ in lines(uid):
        if blocked(u, DISHES[i]) or not is_open(RESTS[DISHES[i]["restaurant_id"]]):
            raise ValueError(f"{DISHES[i]['name']} is unsafe or its restaurant is closed")

@mcp.tool()
def preview_order(ctx: Context) -> Preview:
    """Show this to the user and wait for a yes before place_order."""
    uid, u = me(ctx); validate(uid, u)
    c, cid = view(uid), secrets.token_urlsafe(12)
    q("insert into confirms values(%s,%s,%s,%s,%s)", (cid, uid, json.dumps(lines(uid)), c.total, time.time() + 300))
    r = RESTS[DISHES[c.items[0].dish_id]["restaurant_id"]]
    return Preview(**c.model_dump(), confirmation_id=cid, eta_minutes=eta(u, r, max(DISHES[i.dish_id]["prep_minutes"] for i in c.items)),
                   over_budget=c.total > u["budget"], needs_large_order_confirmation=c.total > 2000)

@mcp.tool()
def place_order(ctx: Context, confirmation_id: str, confirm_large_order: bool = False) -> Order:
    """Place the previewed cart. Set confirm_large_order only after the user separately approves a total above 2000."""
    uid, u = me(ctx); validate(uid, u)
    row = q("select cart,total,expires from confirms where id=%s and uid=%s", (confirmation_id, uid)).fetchone()
    if not row or row[2] < time.time() or row[0] != json.dumps(lines(uid)):
        raise ValueError("invalid or expired confirmation; call preview_order again")
    if row[1] > 2000 and not confirm_large_order: raise ValueError("total is above 2000; ask the user again")
    q("delete from confirms where id=%s", (confirmation_id,))
    oid = q("insert into orders(uid,items,total,placed) values(%s,%s,%s,%s) returning id", (uid, row[0], row[1], time.time())).fetchone()[0]
    q("delete from cart where uid=%s", (uid,))
    return order_view(uid, oid)

@mcp.tool()
def track_order(ctx: Context, order_id: int) -> Order:
    """Current status of your order."""
    return order_view(me(ctx)[0], order_id)

@mcp.tool()
def cancel_order(ctx: Context, order_id: int) -> Order:
    """Cancel before preparation starts."""
    uid = me(ctx)[0]
    if order_view(uid, order_id).status not in ("PLACED", "ACCEPTED"): raise ValueError("too late to cancel")
    q("update orders set cancelled=1 where id=%s", (order_id,))
    return order_view(uid, order_id)

# ---------- HTTP ----------
def route(path, methods):
    def wrap(fn):
        async def handler(req):
            try: return JSONResponse(await fn(req))
            except psycopg.errors.UniqueViolation: return JSONResponse({"error": "email already used"}, 409)
            except (ValueError, KeyError, TypeError) as e: return JSONResponse({"error": str(e)}, 400)
        mcp.custom_route(path, methods=methods)(handler)
    return wrap

@route("/api/eval/token", ["POST"])
async def eval_token(req):
    return {"token": register(f"eval-{secrets.token_hex(8)}@test", secrets.token_hex(16), await req.json())}

@route("/api/signup", ["POST"])
async def signup(req):
    b = await req.json()
    if len(b["password"]) < 8: raise ValueError("password needs 8+ characters")
    return {"token": register(b["email"], b["password"], b["profile"])}

@route("/api/login", ["POST"])
async def login(req):
    b = await req.json()
    row = q("select id,pw from users where email=%s", (b["email"],)).fetchone()
    if row:
        salt, h = row[1].split(":")
        if secrets.compare_digest(h, hashlib.scrypt(b["password"].encode(), salt=salt.encode(), n=2**14, r=8, p=1).hex()):
            token = secrets.token_urlsafe(32)
            q("update users set token=%s where id=%s", (sha(token), row[0]))
            return {"token": token}
    raise ValueError("wrong email or password")

import genie, rest  # web chat and REST routes
app = mcp.streamable_http_app()
