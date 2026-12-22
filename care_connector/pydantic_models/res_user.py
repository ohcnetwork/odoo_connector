from typing import Optional
from pydantic import BaseModel
from enum import Enum
from .res_partner import PartnerData


class UserType(str, Enum):
    portal = "portal"
    internal = "internal"
    public = "public"


class UserData(BaseModel):
    name: str
    login: str
    password: Optional[str] = None
    # Care has checked it. Refusing it here would only stop the user from being saved in Care
    email: Optional[str] = None
    user_type: UserType
    partner_data: PartnerData
