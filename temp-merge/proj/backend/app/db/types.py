from enum import Enum
from typing import Any

from sqlalchemy import JSON, String, Uuid
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

JsonType = JSON().with_variant(JSONB(), "postgresql")
StringArrayType = ARRAY(String()).with_variant(JSON(), "sqlite")
UuidType = Uuid(as_uuid=True)


def enum_type(enum_class: type[Enum], name: str) -> SAEnum:
    return SAEnum(
        enum_class,
        name=name,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        values_callable=lambda enum: [member.value for member in enum],
        length=40,
    )


JsonValue = dict[str, Any] | list[Any]
