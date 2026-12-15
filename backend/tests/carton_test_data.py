"""Shared customer and purchase-order fixtures for carton API tests."""

BASE = "/api/carton-procurement"


def _customer(client, name, factory="huaxing"):
    response = client.post(f"{BASE}/customers", json={
        "factory_id": factory, "customer_code": name.upper(), "customer_name": name,
    })
    assert response.status_code == 201, response.text
    return response.json()


def _orders(client, factory="huaxing"):
    response = client.get(f"{BASE}/orders", params={"factory_id": factory})
    assert response.status_code == 200, response.text
    return response.json()["items"]
