from app.db import get_supabase, get_table_name
from app.models.email_model import EmailModel


def test_email_not_exists():
    supabase = get_supabase()
    email_table = get_table_name("emailing list")
    email = "test@example.com"

    # ensure email not currently in table
    supabase.table(email_table).delete().eq("email", email).execute()

    email_exists = EmailModel().email_exists(email)
    assert not email_exists


def test_email_insert():
    supabase = get_supabase()
    email_table = get_table_name("emailing list")
    email = "test@example.com"

    # ensure email not currently in table
    supabase.table(email_table).delete().eq("email", email).execute()

    # add email
    inserted = EmailModel().insert_email(email)
    assert "message" in inserted
    assert inserted["message"] == "Email inserted successfully"

    # Cleanup
    supabase.table(email_table).delete().eq("email", email).execute()


def test_email_exists():
    supabase = get_supabase()
    email_table = get_table_name("emailing list")
    email = "test@example.com"

    # ensure email not currently in table
    supabase.table(email_table).delete().eq("email", email).execute()

    # add email
    EmailModel().insert_email(email)

    # ensure added email is found
    email_exists = EmailModel().email_exists(email)
    assert email_exists

    # Cleanup
    supabase.table(email_table).delete().eq("email", email).execute()
