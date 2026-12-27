
import json

from jsonschema import validate, ValidationError, SchemaError


class JSONSchemaService:

    def validate_response(
        self,
        response_text: str,
        schema: dict
    ) -> dict:

        try:
            parsed_response = json.loads(response_text)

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
