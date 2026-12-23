"""Run: pytest  (needs DATABASE_URL pointing to a throwaway Postgres database)"""
import pytest
from starlette.testclient import TestClient
import app as core

client = TestClient(core.app)

@pytest.fixture(autouse=True)
def always_open(monkeypatch):
    monkeypatch.setattr(core, "is_open", lambda r: True)  # tests must pass at any hour

def user(diet="veg", allergens=()):
    r = client.post("/api/eval/token", json={"diet": diet, "allergens": list(allergens), "city": "Bengaluru"})
    return {"Authorization": "Bearer " + r.json()["token"]}

def dish(test):
    return next(d for d in core.DISHES.values()
                if core.RESTS[d["restaurant_id"]]["city"] == "Bengaluru" and test(d))

def add(h, d, q=1):
    return client.post("/api/cart/items", headers=h, json={"dish_id": d["id"], "quantity": q})

safe = lambda d: d["veg_type"] == "veg" and not d["allergens"]

def test_allergen_and_diet_are_refused():
    assert add(user(allergens=["peanut"]), dish(lambda d: "peanut" in d["allergens"])).status_code == 400
    assert add(user(), dish(lambda d: d["veg_type"] == "nonveg")).status_code == 400

def test_search_never_shows_unsafe_dishes():
    found = client.get("/api/restaurants", headers=user("jain", ["dairy"])).json()
    assert all(d["jain_friendly"] and "dairy" not in d["allergens"] for d in found)

def test_confirmation_is_required_and_single_use():
    h = user(); add(h, dish(safe))
    cid = client.post("/api/orders/preview", headers=h).json()["confirmation_id"]
    place = lambda c: client.post("/api/orders", headers=h, json={"confirmation_id": c}).status_code
    assert place("fake") == 400
    assert place(cid) == 200
    add(h, dish(safe))
    assert place(cid) == 400

def test_cart_change_cancels_preview():
    h = user(); d = dish(safe); add(h, d)
    cid = client.post("/api/orders/preview", headers=h).json()["confirmation_id"]
    add(h, d, 2)
    assert client.post("/api/orders", headers=h, json={"confirmation_id": cid}).status_code == 400

def test_large_order_needs_second_approval():
    h = user(); add(h, dish(safe), 50)
    body = {"confirmation_id": client.post("/api/orders/preview", headers=h).json()["confirmation_id"]}
    assert client.post("/api/orders", headers=h, json=body).status_code == 400
    assert client.post("/api/orders", headers=h, json={**body, "confirm_large_order": True}).status_code == 200

def test_users_cannot_see_each_others_orders():
    a, b = user(), user(); add(a, dish(safe))
    cid = client.post("/api/orders/preview", headers=a).json()["confirmation_id"]
    oid = client.post("/api/orders", headers=a, json={"confirmation_id": cid}).json()["order_id"]
    assert client.get(f"/api/orders/{oid}", headers=b).status_code == 400

def test_hours_past_midnight(monkeypatch):
    monkeypatch.undo()  # use the real is_open
    class OneAM(core.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 23, 1, 0, tzinfo=tz)
    monkeypatch.setattr(core, "datetime", OneAM)
    assert core.is_open({"is_open": True, "open_hours": "18:00-02:00"})
    assert not core.is_open({"is_open": True, "open_hours": "09:00-22:00"})
    assert not core.is_open({"is_open": False, "open_hours": "18:00-02:00"})

def test_no_token():
    assert client.get("/api/profile").status_code == 401
