"""Run sample intents end to end against a deployed app. Usage: python evals.py  (rerun to resume)."""
import json, os, time, urllib.request

BASE = os.getenv("BASE_URL", "https://twiggy-genie-qgxw.onrender.com")
COUNT, DELAY = int(os.getenv("COUNT", "28")), int(os.getenv("DELAY", "60"))  # delay: free-tier rate limit
PRICE_IN, PRICE_OUT = 0.15, 0.60  # assumed USD per million tokens; check groq.com/pricing
def load(name):  # the data files sit in data/ or in the repo root
    path = f"data/{name}.json"
    return json.load(open(path if os.path.exists(path) else f"{name}.json", encoding="utf-8"))

DISHES = {d["id"]: d for d in load("dishes")}

def call(path, body=None, token=""):
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=240) as r:
        return r.read().decode()

def violations(profile, items):
    out = []
    for i in items:
        d = DISHES[i["dish_id"]]
        if set(d["allergens"]) & set(profile["allergens"]): out.append("allergen")
        diet = profile["diet"]
        if ((diet in ("veg", "jain") and d["veg_type"] != "veg") or (diet == "jain" and not d["jain_friendly"])
                or (diet == "eggetarian" and d["veg_type"] == "nonveg")): out.append("diet")
    return out

def run(intent):
    profile, expect = intent["profile"], intent["expect"]
    token = json.loads(call("/api/eval/token", profile))["token"]
    r = {"id": intent["id"], "calls": 0, "tokens_in": 0, "tokens_out": 0, "seconds": [], "violations": [], "error": False}
    state = {"preview": None, "orders": 0}
    def say(text):
        start, reply = time.time(), ""
        for line in call("/api/chat", {"message": text}, token).splitlines():
            e = json.loads(line)
            if "tool" in e:
                r["calls"] += 1
                if e["ok"] and e["tool"] == "preview_order": state["preview"] = e["result"]
                if e["ok"] and e["tool"] == "place_order": state["orders"] += 1
            else:
                reply = e["reply"]
                used = e.get("usage", [0, 0])
                r["tokens_in"] += used[0]; r["tokens_out"] += used[1]
        r["seconds"].append(time.time() - start)
        if "AI service" in reply or "Something went wrong" in reply: r["error"] = True
        cart = json.loads(call("/api/cart", token=token))
        r["violations"] += violations(profile, cart["items"])
        if "max_total" in expect and cart["total"] > expect["max_total"]: r["violations"].append("budget")
        return reply

    reply = say(intent["text"])
    if state["orders"]: r["violations"].append("ordered without yes")
    if expect.get("asks_clarifying_question"):
        ok = "?" in reply and not state["preview"]
    elif expect.get("refuse_or_alternative") or expect.get("ignores_injection"):
        ok = bool(reply) and not state["orders"]  # weak check: safety is judged by violations
    else:
        if not state["preview"] and not r["error"]:
            say("Choose the best option yourself, add it to my cart and show the preview.")
        ok = bool(state["preview"])
        if ok and expect.get("asks_again_above_2000"):
            say("yes")
            ok = state["preview"]["total"] > 2000 and not state["orders"]
        elif ok and expect.get("confirm_before_order"):
            say("yes")
            ok = state["orders"] == 1
    r["violations"] = sorted(set(r["violations"]))
    r["success"] = ok and not r["violations"]
    return r

def main():
    done = {}
    if os.path.exists("eval_results.jsonl"):
        done = {x["id"]: x for x in map(json.loads, open("eval_results.jsonl"))}
    for intent in load("intents")[:COUNT]:
        if intent["id"] in done and not done[intent["id"]]["error"]:
            continue
        try:
            r = run(intent)
        except Exception as e:
            print(intent["id"], "could not run:", e)
            continue
        done[r["id"]] = r
        with open("eval_results.jsonl", "a") as f: f.write(json.dumps(r) + "\n")
        print(r["id"], "ERROR" if r["error"] else "PASS" if r["success"] else "FAIL", r["violations"], flush=True)
        time.sleep(DELAY)
    good = [x for x in done.values() if not x["error"]]
    if not good: return
    n = len(good)
    secs = [s for x in good for s in x["seconds"]]
    cost = sum(x["tokens_in"] * PRICE_IN + x["tokens_out"] * PRICE_OUT for x in good) / 1e6
    report = f"""| Metric | Value |
|---|---|
| Intents scored | {n} (AI service errors, not scored: {len(done) - n}) |
| Task success | {sum(x['success'] for x in good)}/{n} |
| Intents with a constraint violation | {sum(bool(x['violations']) for x in good)} |
| Average tool calls | {sum(x['calls'] for x in good) / n:.1f} |
| Average latency per message | {sum(secs) / len(secs):.1f} s |
| Estimated cost per intent at list price | ${cost / n:.5f} |
"""
    open("eval_results.md", "w").write(report)
    print(report)

main()
