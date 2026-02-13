import pytest
from app.models.email_model import EmailModel
from app.services.email_service import EmailService

def test_valid_email():
    email = "test.email@gmail.com"
    assert EmailService._validate_email(email)


def test_invalid_email():
    email = "test..email@gmail.com"
    
    assert not EmailService._validate_email(email)

def test_add_email_success(monkeypatch):
    email = "test.email@gmail.com"
    
    def mock_email_not_exists(email):
        return False
    
    def mock_insert_email(email):
        return {"message": "Email inserted successfully"}
    
    monkeypatch.setattr(EmailModel, "email_exists", mock_email_not_exists)
    monkeypatch.setattr(EmailModel, "insert_email", mock_insert_email)

    result = EmailService.add_email(email)
    assert result["message"] == "Email inserted successfully"

