"""
Tests for restocking endpoints (budget recommendations and submitted orders).
"""
import pytest

import main


@pytest.fixture(autouse=True)
def reset_restocking_orders():
    """Submitted orders live in module memory; isolate each test."""
    main.restocking_orders.clear()
    yield
    main.restocking_orders.clear()


class TestRestockingRecommendations:
    """Test suite for GET /api/restocking/recommendations."""

    def test_zero_budget_recommends_nothing(self, client):
        response = client.get("/api/restocking/recommendations?budget=0")
        assert response.status_code == 200
        data = response.json()
        assert data["items"] == []
        assert data["total_cost"] == 0
        assert data["remaining_budget"] == 0
        assert data["total_needed_cost"] > 0

    def test_negative_budget_rejected(self, client):
        response = client.get("/api/restocking/recommendations?budget=-5")
        assert response.status_code == 422

    def test_recommendations_stay_within_budget(self, client):
        for budget in [50, 500, 2500, 7000]:
            data = client.get(f"/api/restocking/recommendations?budget={budget}").json()
            assert data["total_cost"] <= budget
            assert data["total_cost"] == pytest.approx(sum(i["line_total"] for i in data["items"]))
            assert data["remaining_budget"] == pytest.approx(budget - data["total_cost"])

    def test_large_budget_covers_every_gap(self, client):
        data = client.get("/api/restocking/recommendations?budget=1000000").json()
        assert data["total_cost"] == pytest.approx(data["total_needed_cost"])

        forecasts = {f["item_sku"]: f for f in client.get("/api/demand").json()}
        for item in data["items"]:
            f = forecasts[item["item_sku"]]
            assert item["quantity"] == f["forecasted_demand"] - f["current_demand"]

    def test_items_with_no_gap_are_excluded(self, client):
        data = client.get("/api/restocking/recommendations?budget=1000000").json()
        recommended = {i["item_sku"] for i in data["items"]}
        for f in client.get("/api/demand").json():
            if f["forecasted_demand"] <= f["current_demand"]:
                assert f["item_sku"] not in recommended

    def test_increasing_trend_served_first(self, client):
        data = client.get("/api/restocking/recommendations?budget=1000000").json()
        trends = [i["trend"] for i in data["items"]]
        order = {"increasing": 0, "stable": 1, "decreasing": 2}
        assert trends == sorted(trends, key=order.get)

    def test_small_budget_buys_partial_top_priority_item(self, client):
        full = client.get("/api/restocking/recommendations?budget=1000000").json()
        top = full["items"][0]
        budget = top["unit_cost"] * 3 + 1
        data = client.get(f"/api/restocking/recommendations?budget={budget}").json()
        assert len(data["items"]) == 1
        assert data["items"][0]["item_sku"] == top["item_sku"]
        assert data["items"][0]["quantity"] == 3


class TestRestockingOrders:
    """Test suite for /api/restocking/orders."""

    def test_no_orders_initially(self, client):
        response = client.get("/api/restocking/orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_order_uses_server_prices_and_max_lead_time(self, client):
        forecasts = {f["item_sku"]: f for f in client.get("/api/demand").json()}
        payload = {"items": [
            {"item_sku": "WDG-001", "quantity": 10},
            {"item_sku": "GSK-203", "quantity": 4},
        ]}
        response = client.post("/api/restocking/orders", json=payload)
        assert response.status_code == 201
        order = response.json()

        expected_total = 10 * forecasts["WDG-001"]["unit_cost"] + 4 * forecasts["GSK-203"]["unit_cost"]
        assert order["total_value"] == pytest.approx(expected_total)
        assert order["lead_time_days"] == max(
            forecasts["WDG-001"]["lead_time_days"], forecasts["GSK-203"]["lead_time_days"]
        )
        assert order["status"] == "Submitted"
        assert order["order_number"].startswith("RST-")
        assert len(order["expected_delivery"]) == 10  # YYYY-MM-DD

    def test_created_orders_listed_newest_first(self, client):
        client.post("/api/restocking/orders", json={"items": [{"item_sku": "WDG-001", "quantity": 1}]})
        client.post("/api/restocking/orders", json={"items": [{"item_sku": "FLT-405", "quantity": 2}]})
        orders = client.get("/api/restocking/orders").json()
        assert [o["id"] for o in orders] == ["2", "1"]

    def test_unknown_sku_rejected(self, client):
        response = client.post("/api/restocking/orders", json={"items": [{"item_sku": "NOPE-000", "quantity": 1}]})
        assert response.status_code == 400
        assert "NOPE-000" in response.json()["detail"]
        assert client.get("/api/restocking/orders").json() == []

    @pytest.mark.parametrize("payload", [
        {"items": []},
        {"items": [{"item_sku": "WDG-001", "quantity": 0}]},
        {"items": [{"item_sku": "WDG-001", "quantity": -3}]},
        {},
    ])
    def test_invalid_payload_rejected(self, client, payload):
        response = client.post("/api/restocking/orders", json=payload)
        assert response.status_code == 422
