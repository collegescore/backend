from typing import Optional
from app.models.email_model import EmailModel
import re


class EmailService:

    @staticmethod
    def add_email(email: str, target_college: Optional[str] = None):
        if not EmailService._validate_email(email):
            raise ValueError("Invalid email")

        # if email already exists in the database, raise an error
        if EmailModel().email_exists(email):
            raise ValueError("Email already exists")

        clean_college = (
            target_college.strip()[:200]
            if isinstance(target_college, str) and target_college.strip()
            else None
        )

        # return result of inserting email to db
        if clean_college is not None:
            return EmailModel().insert_email(email, target_college=clean_college)
        return EmailModel().insert_email(email)

    @staticmethod
    # the logic in this funciton is replicated in src/lib/emailValidation.ts in the frontend.
    # if changes logic here, make sure to update there as well.
    def _validate_email(email: str) -> bool:
        # email: usernamename@address
        # ^(?!\.)(?!.*\.\.)[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+ allowed characters in username, prevents consecutive periods
        # @ mandatory separator
        # [A-Za-z0-9.-]+ domain name
        # \.[A-Za-z]{2,7} extension like .com, .org, .uk

        pattern = (
            r"^(?!\.)(?!.*\.\.)[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+"
            r"@[a-zA-Z0-9-]+\.[a-zA-Z]{2,7}$"
        )

        return re.fullmatch(pattern, email) is not None
