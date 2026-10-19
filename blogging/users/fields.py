import json

from cryptography.fernet import Fernet
from django.conf import settings
from django.db import models


# TODO: Maybe extract the commonalities between these later, if we need more encrypted fields.
class EncryptedJSONField(models.TextField):
    def from_db_value(self, value, _expression, _connection):
        if value is None:
            return None
        fernet = Fernet(settings.FERNET_KEY.encode())
        decrypted = fernet.decrypt(value.encode()).decode()
        return json.loads(decrypted)

    def get_prep_value(self, value):
        if value is None:
            return None
        fernet = Fernet(settings.FERNET_KEY.encode())
        raw = json.dumps(value).encode()
        token = fernet.encrypt(raw).decode()
        return token


class EncryptedTextField(models.TextField):
    def from_db_value(self, value, _expression, _connection):
        if value is None:
            return None
        fernet = Fernet(settings.FERNET_KEY.encode())
        decrypted = fernet.decrypt(value.encode()).decode()
        return decrypted

    def get_prep_value(self, value):
        if value is None:
            return None
        fernet = Fernet(settings.FERNET_KEY.encode())
        token = fernet.encrypt(value.encode()).decode()
        return token
