import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_health(client):
    client.force_authenticate(None)
    assert client.get(reverse("health-live")).status_code == 200
    assert client.get(reverse("health-ready")).status_code == 200


def test_me_excludes_sensitive_fields(client, owner):
    response = client.get(reverse("me"))
    assert response.status_code == 200
    assert response.data["id"] == str(owner.id)
    assert "password" not in response.data and "email" not in response.data


def test_catalog_nested_features(client, feature, org):
    response = client.get(reverse("products"))
    assert response.status_code == 200
    assert response.data["results"][0]["features"][0]["id"] == str(feature.id)


def test_schema_generated(client):
    response = client.get(reverse("schema"), HTTP_ACCEPT="application/vnd.oai.openapi+json")
    assert response.status_code == 200
    assert "/api/v1/organizations/" in response.data["paths"]


def test_schema_is_public_without_exposing_protected_apis(client):
    client.force_authenticate(None)
    assert client.get(reverse("schema")).status_code == 200
    assert client.get(reverse("me")).status_code == 403
