from typing import Dict, List, Optional, Tuple
import requests
import json
import os
import io
import boto3
import ast
from boto3.dynamodb.conditions import Attr


# ---------- config Rainworx ----------------

base_url = "https://www.vehiculoschocados.cl"
url = f"{base_url}/api/listing"

username = "vedisaremates"
password = "vedisa8620"


# ---------- config DynamoDB -----------------

dynamo = boto3.resource("dynamodb", region_name="us-east-1")
table_name = os.environ.get("PRODUCTS_TABLE")
table = dynamo.Table(table_name)




class RainworxRepository:
    def __init__(self, table_dynamo):
        self.table = table_dynamo

    def get_items(self, limit: int = 10) -> list[dict]:
        filter_expr = (
            Attr("processed").eq(True)
            & (Attr("uploaded_to_web").not_exists() | Attr("uploaded_to_web").eq(False))
        )

        items: List[Dict] = []
        last_evaluated_key: Optional[Dict] = None

        while len(items) < limit:
            scan_kwargs = {
                "FilterExpression": filter_expr,
                "Limit": 20,
            }
            if last_evaluated_key:
                scan_kwargs["ExclusiveStartKey"] = last_evaluated_key

            response = self.table.scan(**scan_kwargs)
            items.extend(response.get("Items", []))
            last_evaluated_key = response.get("LastEvaluatedKey")

            if not last_evaluated_key:
                break

        return items[:limit]

    def put_flag_uploaded(self, stock_number: str):
        self.table.update_item(
            Key={"stock_number": stock_number},
            UpdateExpression="SET uploaded_to_web = :v",
            ExpressionAttributeValues={":v": True},
        )


class Rainworx_API:
    def __init__(self, URL: str, username: str, password: str):
        self.base_url = URL
        self.username = username
        self.headers = {
            "Authorization": f"RWX_BASIC {username}:{password}",
            "Content-Type": "application/json; charset=utf-8",
            "Host": "vehiculoschocados.cl",
            "User-Agent": "Mozilla/5.0",
        }
        self.media_headers = {
            "Authorization": f"RWX_BASIC {username}:{password}",
            "User-Agent": "Mozilla/5.0",
        }


    def build_payload_from_item(self, item: dict) -> dict:
        fields = item.get("fields", {})

        # Base / root-level fields
        stock_number = item.get("stock_number", "")
        title = item.get("showName", "Sin Título")
        subtitle = item.get("showName", "")
        description = item.get("Description", "")

        # Price shown in description (comes from fields.price)
        price_reference = fields.get("price", 0)

        items_payload = {
            "CategoryID": "173261",
            "StoreID": "",
            "EventID": "09693516",
            "ListingType": "Auction",
            "Currency": "CLP",
            "LineageString": "Category D",
            "SaveAsDraft": "true",
            "LotNumber": stock_number,
            "Title": title,
            "Subtitle": subtitle,
            "Description": f"""
                <p>{title}</p></br>
                <div style="background:#ffe9b3;padding:10px 15px;border-radius:8px;
                            font-size:20px;font-weight:bold;color:#c0392b;
                            text-align:center;border:2px solid #f39c12;">
                    Precio Referencial Publicación: ${price_reference}
                </div>
                </br></br>{description}
            """,
            "Price": "1",
            "IsTaxable": "True",
            "AllCategories": "50,27,9,173261",
        }

        # Rainworx ⇐ DynamoDB equivalency
        FIELD_MAP = {
            "ReservePrice": ("fields", "price_second", 0),
            "COMBUSTIBLE": ("item", "fuelTypeName", ""),
            "CILINDRADA": ("item", "cylinder_capacity", ""),

            "VERSION": ("fields", "ver", ""),
            "UNICO PROPIETARIO": ("fields", "unico_propietario", False),
            "UBICACION": ("fields", "ubi", ""),
            "TRANSMISION": ("fields", "transmission", ""),
            "TRACCION": ("fields", "drive_type", ""),
            "TIPO DE VEHICULO": ("fields", "trim", ""),
            "SINIESTRO": ("fields", "n°s", ""),
            "SEGURO OBLIGATORIO VENCE": ("fields", "vso", ""),
            "RUT PROPIETARIO ANTERIOR": ("fields", "rpa", ""),
            "REV TECNICA O HOMOLOGACION VENCE": ("fields", "vrt", ""),
            "PRUEBA BASICA MOTOR": ("fields", "pdm", ""),
            "PRUEBA BASICA DESPLAZAMIENTO": ("fields", "pdd", ""),
            "PERMISO DE CIRCULACION VENCE": ("fields", "vpc", ""),

            "PATENTE": ("item", "license_plate", ""),
            "NRO VIN": ("item", "vin", ""),
            "NRO MOTOR": ("item", "engine_number", ""),
            "MODELO": ("item", "model_name", ""),
            "MARCA": ("item", "brand_name", ""),
            "COLOR": ("item", "color", ""),
            "ANO": ("item", "year", ""),

            "NRO SERIE": ("fields", "nds", ""),
            "NRO CHASIS": ("fields", "n_de_chasis", ""),
            "NOMBRE PROPIETARIO ANTERIOR": ("fields", "npa", ""),
            "MULTAS DE TRANSITO": ("fields", "mul", ""),
            "LLAVES": ("fields", "lla", False),
            "KILOMETRAJE": ("fields", "mileage", "0"),
            "ESTADO AIRBAGS": ("fields", "eda", ""),
            "ARO": ("fields", "aro", ""),
            "TAG": ("fields", "tag", ""),
            "Transportista": ("fields", "tra", ""),
            "Taller": ("fields", "tal", ""),
        }

        # Inject mapped fields
        for rainworx_key, (source, key, default) in FIELD_MAP.items():
            if source == "item":
                value = item.get(key, default)
            else:  # source == "fields"
                value = fields.get(key, default)

            items_payload[rainworx_key] = value

        return {
            "CultureUIName": "es",
            "CultureName": "es",
            "FBOUserName": self.username,
            "ActingUserName": self.username,
            "Items": items_payload,
            "Raw": None,
        }

    def process_put_item(self, payload: dict) -> Tuple[Optional[str], bool]:
        response = requests.post(url, headers=self.headers, data=json.dumps(payload))

        if response.status_code == 201:
            location = response.headers.get("Location")
            if location:
                return location.rstrip("/").split("/")[-1], False
            return None, False

        try:
            data = response.json()
        except ValueError:
            data = {}

        details = data.get("Details", [])
        if any("LotNumber_Exists" in str(d) for d in details):
            return None, True

        return None, False

    def get_images(self, item: dict) -> list[str]:
        images_item = item.get("gallery", {})
        if isinstance(images_item, str):
            images_item = ast.literal_eval(images_item)

        urls = []
        for section in images_item.values():
            for img in section.get("image_url", []):
                if img.get("url"):
                    urls.append(img["url"])

        return urls[:10]

    def download_image(self, url_image: str, nro_image: int) -> Optional[str]:
        response = requests.get(url_image, stream=True)
        response.raise_for_status()

        img_buffer = io.BytesIO(response.content)
        files = {"MyFile": (f"image_{nro_image}.jpg", img_buffer)}
        data = {"context": "UploadListingImage"}

        upload_response = requests.post(
            f"{base_url}/api/media",
            headers=self.media_headers,
            files=files,
            data=data,
        )
        upload_response.raise_for_status()

        media_list = upload_response.json()
        return media_list[0].get("GUID") if media_list else None

    def asign_images_to_item(self, media_guid: str, listing_id: str, nro_image: int):
        payload = {
            "CultureUIName": "es",
            "CultureName": "es",
            "FBOUserName": username,
            "ActingUserName": username,
            "Items": {
                "ListingID": listing_id,
                f"media_guid_{media_guid}": media_guid,
                f"media_ordr_{media_guid}": str(nro_image),
            },
        }

        requests.put(
            f"{base_url}/api/listing",
            headers={**self.media_headers, "Content-Type": "application/json"},
            data=json.dumps(payload),
        )


def process_item():
    repo = RainworxRepository(table)
    api = Rainworx_API(url, username, password)

    items = repo.get_items()
    for item in items:
        stock_number = item.get("stock_number")
        payload = api.build_payload_from_item(item)

        listing_id, exists = api.process_put_item(payload)

        if exists:
            repo.put_flag_uploaded(stock_number)
            continue

        if listing_id:
            for idx, img_url in enumerate(api.get_images(item)):
                guid = api.download_image(img_url, idx)
                if guid:
                    api.asign_images_to_item(guid, listing_id, idx)

        repo.put_flag_uploaded(stock_number)


def lambda_handler(event, context):
    process_item()
    return {"status": "ok"}
