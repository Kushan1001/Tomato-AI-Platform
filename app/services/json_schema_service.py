import json
import re

from jsonschema import validate, ValidationError, SchemaError



def strip_fences(text: str) -> str:
    """Models sometimes wrap JSON in a Markdown code block."""
    match = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", text or "", re.DOTALL)
    return match.group(1) if match else text


class JSONSchemaService:

    def validate_response(
        self,
        response_text: str,
        schema: dict
    ) -> dict:

        try:
            parsed_response = json.loads(strip_fences(response_text))

        except json.JSONDecodeError as error:
            return {
                "valid": False,
                "data": None,
                "error": f"Invalid JSON: {error.msg}"
            }

        try:
            validate(
                instance=parsed_response,
                schema=schema
            )

            return {
                "valid": True,
                "data": parsed_response,
                "error": None
            }

        except ValidationError as error:
            return {
                "valid": False,
                "data": parsed_response,
                "error": (
                    f"Validation failed at "
                    f"{list(error.absolute_path)}: {error.message}"
                )
            }

        except SchemaError as error:
            return {
                "valid": False,
                "data": None,
                "error": f"Invalid JSON schema: {error.message}"
            }


json_schema_service = JSONSchemaService()
