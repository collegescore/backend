import pytest
from app.models.email_model import EmailModel
from app.services.email_service import EmailService

def test_valid_email():
    email = "test.email@gmail.com"
    assert EmailService._validate_email(email)


def test_invalid_email():
    email = "test..email@gmail.com"
    
    with pytest.raises(ValueError, match="Invalid email"):
       EmailService._validate_email(email)

def test_add_email_success(monkeypatch):
    def mock_email_not_exists(self,email):
        return False
    def mock_insert_email(self,email):
        return {"message": "Email inserted successfully"}
    
    monkeypatch.setattr(EmailService, "email_exists", mock_email_not_exists)
    monkeypatch.setattr(EmailService, "insert_email", mock_insert_email)

    email = "test.email@gmail.com"
    result = EmailService.add_email(email)
    assert result["message"] == "Email inserted successfully"

