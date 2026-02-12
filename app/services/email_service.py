from backend.app.models.email_model import EmailModel
import re

class EmailService:

    @staticmethod
    def add_email(email: str):
        if not EmailService._validate_email(email):
            raise ValueError("Invalid email")
        
        #if email already exists in the database, raise an error
        if EmailModel.email_exists(email):
            raise ValueError("Email already exists")

        #Add email, if error arrises it will be raised from email_model
        EmailModel.add_email(email)

        return {"message": "Email added successfully"}
    
    @staticmethod
    def _validate_email(email: str) -> bool:
        # email: usernamename@address
        # ^(?!\.)(?!.*\.\.)[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+ allowed characters in username, prevents consecutive periods
        # @ mandatory separator
        # [A-Za-z0-9.-]+ domain name 
        # \.[A-Za-z]{2,7} extension like .com, .org, .uk

        pattern = (r"^(?!\.)(?!.*\.\.)[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+"

               r"@[a-zA-Z0-9-]+\.[a-zA-Z]{2,7}$")

        return re.fullmatch(pattern, email) is not None