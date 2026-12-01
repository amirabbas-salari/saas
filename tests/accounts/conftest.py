import pytest
from django.urls import reverse
from rest_framework.test import APIClient


@pytest.fixture
def browser():
    return APIClient(enforce_csrf_checks=True)


def csrf(browser):
    response = browser.get(reverse("accounts:csrf"))
    assert response.status_code == 200
    return response.json()["csrf_token"]


def sign_in(browser, username="owner", password="test-password-123"):
    response = browser.post(
        reverse("accounts:login"),
        {"username": username, "password": password},
        format="json",
        HTTP_X_CSRFTOKEN=csrf(browser),
    )
    assert response.status_code == 200, response.content
    return response.json()["csrf_token"]
