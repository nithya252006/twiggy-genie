import requests, json
B="http://localhost:8000"
t=requests.post(B+"/api/eval/token",json={"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}).json()["token"]
def call(n,a={}):
    r=requests.post(B+"/mcp",headers={"Authorization":"Bearer "+t,"Accept":"application/json, text/event-stream"},
      json={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":n,"arguments":a}}).json()["result"]
    print(n,r.get("isError"),r["content"][0]["text"][:160] if r["content"] else r); return r
s=call("search_restaurants")
if s["content"]:
    call("add_to_cart",{"dish_id":s["structuredContent"]["result"][0]["id"]})
    p=call("preview_order")["structuredContent"]
    call("place_order",{"confirmation_id":"fake"})
    call("place_order",{"confirmation_id":p["confirmation_id"]})
    call("place_order",{"confirmation_id":p["confirmation_id"]})
call("add_to_cart",{"dish_id":"D0002"})
