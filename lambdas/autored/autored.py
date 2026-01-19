import json
import requests
import boto3
import os
from boto3.dynamodb.conditions import Attr

# -----------------------------
# Constants
# -----------------------------
URL = "https://app.autored.cl/api/v1/license_plate_data"
URL_PRICE = "https://app.autored.cl/api/v1/suggested_price"
NEW_ENDPOINT = "https://app.autored.cl/api/v2/Vehicles/info"
AUTH_LINK = "https://app.autored.cl/api/v2/auth/login"

HEADERS = {
    "token": "88SSanhPeRjaKTAw4Bcq",
    "email": "irodriguez@vedisaremates.cl",
}

HEADERS_JSON = {
    "Content-Type": "application/json",
    "Accept": "application/json",
}

PAYLOAD = {
    "password": HEADERS["token"],
    "email": HEADERS["email"],
}

DYNAMO_TABLE_NAME = os.environ.get("PRODUCTS_TABLE")
PROCESS_FUNCTION_NAME = os.environ["PROCESS_FUNCTION_NAME"]

lambda_client = boto3.client("lambda")

# -----------------------------
# Autored API
# -----------------------------
class AutoredAPI:
    def __init__(
        self,
        email,
        token,
        url_license,
        url_price,
        headers_json,
        auth_link,
        payload,
        new_endpoint,
    ):
        self.session = requests.Session()
        self.email = email
        self.token = token
        self.URL = url_license
        self.URL_PRICE = url_price
        self.HEADERS_JSON = headers_json
        self.PAYLOAD = payload
        self.AUTH_LINK = auth_link
        self.NEW_ENDPOINT = new_endpoint

    def token_auth(self):
        r = requests.post(
            self.AUTH_LINK,
            json=self.PAYLOAD,
            headers=self.HEADERS_JSON,
            timeout=10,
        )
        r.raise_for_status()
        return r.json()["accessToken"]

    def update_session_headers(self):
        self.session.headers.update(
            {
                "email": self.email,
                "token": self.token,
                "User-Agent": "GlueClient/1.0",
            }
        )

    def get_info(self, license_plate: str):
        r = self.session.post(
            self.URL,
            files={"license_plate": (None, license_plate)},
            timeout=10,
        )
        return r.json() if r.status_code == 200 else None

    def get_info_motor(self, license_plate: str, token: str):
        r = requests.get(
            self.NEW_ENDPOINT,
            headers={"Authorization": f"Bearer {token}"},
            params={"licensePlate": license_plate},
            timeout=10,
        )
        return r.json() if r.status_code == 200 else None

    def get_price(self, brand_id, model_id, version_id, request_id, year):
        r = self.session.post(
            self.URL_PRICE,
            files={
                "brand_id": (None, str(brand_id)),
                "model_id": (None, str(model_id)),
                "version_id": (None, str(version_id)),
                "request_id": (None, str(request_id)),
                "year": (None, str(year)),
            },
            timeout=10,
        )
        return r.json() if r.status_code == 200 else None


# -----------------------------
# DynamoDB Repository
# -----------------------------
class Glo3DDynamoRepository:
    def __init__(self, table_name):
        self.table = boto3.resource("dynamodb").Table(table_name)

    def get_unprocessed_items(self, limit=None):
        filter_expr = Attr("processed").eq(False) | Attr("processed").not_exists()
        params = {"FilterExpression": filter_expr}

        items = []
        while True:
            resp = self.table.scan(**params)
            items.extend(resp.get("Items", []))

            if limit is not None and len(items) >= limit:
                return items[:limit]

            if "LastEvaluatedKey" not in resp:
                break

            params["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

        return items

    def update_item_with_processed_flag(self, stock_number, updates):
        update_parts = []
        names = {}
        values = {}

        for k, v in updates.items():
            names[f"#{k}"] = k
            values[f":{k}"] = v
            update_parts.append(f"#{k} = :{k}")

        names["#processed"] = "processed"
        values[":processed"] = True
        update_parts.append("#processed = :processed")

        self.table.update_item(
            Key={"stock_number": stock_number},
            UpdateExpression="SET " + ", ".join(update_parts),
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
        )


# -----------------------------
# Main Processor
# -----------------------------
class ProcessAutored:
    def __init__(self, repo):
        self.repo = repo
        self.api = AutoredAPI(
            email=HEADERS["email"],
            token=HEADERS["token"],
            url_license=URL,
            url_price=URL_PRICE,
            headers_json=HEADERS_JSON,
            auth_link=AUTH_LINK,
            payload=PAYLOAD,
            new_endpoint=NEW_ENDPOINT,
        )

    def process(self, limit=None):
        items = self.repo.get_unprocessed_items(limit)
        if not items:
            return

        self.api.update_session_headers()
        token = self.api.token_auth()

        for item in items:
            stock_number = str(item["stock_number"])
            license_plate = stock_number.strip()

            if not license_plate:
                continue

            updates = {"fields": {}}

            info = self.api.get_info(license_plate)
            info_motor = self.api.get_info_motor(license_plate, token)

            if info_motor:
                updates["fields"].update(
                    {
                        "ndm": info_motor.get("engine_number"),
                        "ppu": info_motor.get("license_plate"),
                        "drive_type": info_motor.get("traction"),
                        "ver": info_motor.get("version_name"),
                        "n_de_vin": info_motor.get("vin"),
                    }
                )

                updates.update(
                    {
                        "extracted_vin": info_motor.get("extracted_vin"),
                        "fuelTypeName": info_motor.get("fuelTypeName"),
                        "fuel_type": info_motor.get("fuel_type"),
                        "model_image": info_motor.get("model_image"),
                        "model_url": info_motor.get("model_url"),
                        "new_version": info_motor.get("new_version"),
                        "original_brand_name": info_motor.get("original_brand_name"),
                        "original_extracted_version": info_motor.get(
                            "original_extracted_version"
                        ),
                        "tractionName": info_motor.get("tractionName"),
                        "transmission": info_motor.get("transmission"),
                        "transmissionName": info_motor.get("transmissionName"),
                    }
                )

            if info:
                updates.update(
                    {
                        "brand_id": info.get("brand_id"),
                        "model_id": info.get("model_id"),
                        "version_id": info.get("version_id"),
                        "request_id": info.get("request_id"),
                        "cylinder_capacity": info.get("cylinder_capacity"),
                        "original_model_name": info.get("original_model_name"),
                        "showName": info.get("showName"),
                    }
                )

                updates["fields"].update(
                    {
                        "make": info.get("brand_name"),
                        "model": info.get("model_name"),
                        "year": info.get("year"),
                        "trim": info.get("vehicle_type"),
                        "exterior_color": info.get("color"),
                    }
                )

                if all(
                    [
                        info.get("brand_id"),
                        info.get("model_id"),
                        info.get("version_id"),
                        info.get("request_id"),
                        info.get("year"),
                    ]
                ):
                    price = self.api.get_price(
                        info["brand_id"],
                        info["model_id"],
                        info["version_id"],
                        info["request_id"],
                        info["year"],
                    )
                    if price:
                        updates["suggested_price"] = price.get(
                            "publication", {}
                        ).get("suggested_price")

            # remove None values
            updates["fields"] = {
                k: v for k, v in updates["fields"].items() if v is not None
            }

            existing_fields = item.get("fields", {})
            updates["fields"] = {**existing_fields, **updates["fields"]}

            if not updates["fields"]:
                updates.pop("fields")

            if updates:
                self.repo.update_item_with_processed_flag(stock_number, updates)


# -----------------------------
# Lambda entrypoint
# -----------------------------
def lambda_handler(event, context):
    repo = Glo3DDynamoRepository(DYNAMO_TABLE_NAME)
    ProcessAutored(repo).process()

    lambda_client.invoke(
        FunctionName=PROCESS_FUNCTION_NAME,
        InvocationType="Event",
        Payload=json.dumps({"source": "autored"}).encode("utf-8"),
    )
