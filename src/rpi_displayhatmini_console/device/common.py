from pydantic import ConfigDict, alias_generators

DEVICE_MODEL_CONFIG: ConfigDict = ConfigDict(
    arbitrary_types_allowed=True,
    alias_generator=alias_generators.to_camel,
    populate_by_name=True,
)
"""
Pydantic model configuration for device models.
"""
