import pytest
from django.test import Client


@pytest.mark.django_db
def test_home_page_confirms_the_local_environment_is_ready():
    response = Client().get("/")
    assert response.status_code == 200
    assert b"The backend is up." in response.content
