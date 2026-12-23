"""REST Commerce API. It calls the same functions as the MCP tools, so the rules are identical."""
from types import SimpleNamespace as NS
from starlette.responses import JSONResponse
import app as core

def route(path, method, fn):
    async def handler(req):
        try:
            _, user = core.auth(req.headers.get("authorization", ""))
        except ValueError as e:
            return JSONResponse({"error": str(e)}, 401)
        try:
            ctx = NS(request_context=NS(request=req))
            body = await req.json() if method == "POST" and await req.body() else {}
            out = fn(ctx, user, req, body)
            dump = lambda x: x.model_dump() if hasattr(x, "model_dump") else x
            return JSONResponse(dump(out))
        except (ValueError, KeyError, TypeError) as e:
            return JSONResponse({"error": str(e)}, 400)
    core.mcp.custom_route(path, methods=[method])(handler)

def restaurants(ctx, user, req, body):
    p = req.query_params
    found = core.search(user, p.get("query", ""), p.get("cuisine", ""), int(p.get("max_price", 0)),
                        float(p.get("min_rating", 0)), int(p.get("max_eta", 0)), limit=len(core.DISHES))
    if p.get("veg") == "true":
        found = [d for d in found if d["veg_type"] == "veg"]
    return found[:50]

oid = lambda req: int(req.path_params["id"])
route("/api/restaurants", "GET", restaurants)
route("/api/menu/{id}", "GET", lambda c, u, r, b: core.get_menu(c, r.path_params["id"]))
route("/api/cart/items", "POST", lambda c, u, r, b: core.add_to_cart(c, b["dish_id"], int(b.get("quantity", 1))))
route("/api/orders/preview", "POST", lambda c, u, r, b: core.preview_order(c))
route("/api/orders", "POST", lambda c, u, r, b: core.place_order(c, b["confirmation_id"], b.get("confirm_large_order") is True))
route("/api/orders/{id}", "GET", lambda c, u, r, b: core.track_order(c, oid(r)))
route("/api/orders/{id}/cancel", "POST", lambda c, u, r, b: core.cancel_order(c, oid(r)))
route("/api/profile", "GET", lambda c, u, r, b: u)
