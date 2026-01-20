from typing import Dict, List, Optional, Tuple
import requests
import json
import os
import io
import boto3
import ast
from boto3.dynamodb.conditions import Attr
from decimal import Decimal

# ---------- helpers ----------------

def everything_to_string(obj):
    """Recursively convert ANY object to strings (Rainworx-safe)."""
    if isinstance(obj, dict):
        return {k: everything_to_string(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [everything_to_string(v) for v in obj]
    if obj is None:
        return ""
    if isinstance(obj, bool):
        return "true" if obj else "false"
    if isinstance(obj, (int, float, Decimal)):
        return str(obj)
    return str(obj)

def to_bool(value):
    if value is None:
        return ""
    v = str(value).strip().lower()
    return "true" if v in ("si", "sí", "yes", "true", "1") else "false"


def to_int(value):
    if value is None:
        return ""
    v = str(value).strip().lower()
    if v in ("si", "sí", "yes", "true"):
        return "1"
    if v in ("no", "false"):
        return "0"
    try:
        return str(int(v))
    except Exception:
        return "0"

def format_clp(value) -> str:
    if value in (None, "", 0):
        return "0"
    try:
        return f"{int(value):,}".replace(",", ".")
    except Exception:
        return "0"
# ---------- config Rainworx ----------------

BASE_URL = "https://www.vehiculoschocados.cl"
LISTING_URL = f"{BASE_URL}/api/listing"

USERNAME = "vedisaremates"
PASSWORD = "vedisa8620"


# ---------- config DynamoDB -----------------

dynamo = boto3.resource("dynamodb", region_name="us-east-1")
TABLE_NAME = os.environ.get("PRODUCTS_TABLE")
table = dynamo.Table(TABLE_NAME)


# ---------- Repository ----------------------

class RainworxRepository:
    def __init__(self, table_dynamo):
        self.table = table_dynamo

    def get_items(self, limit: int = 10) -> list[dict]:
        filter_expr = (
            Attr("processed").eq(True)
            & (Attr("uploaded_to_web").not_exists() | Attr("uploaded_to_web").eq(False))
        )

        items = []
        last_key = None

        while len(items) < limit:
            params = {
                "FilterExpression": filter_expr,
                "Limit": 20,
            }
            if last_key:
                params["ExclusiveStartKey"] = last_key

            resp = self.table.scan(**params)
            items.extend(resp.get("Items", []))
            last_key = resp.get("LastEvaluatedKey")

            if not last_key:
                break

        return items[:limit]

    def mark_uploaded(self, stock_number: str):
        self.table.update_item(
            Key={"stock_number": stock_number},
            UpdateExpression="SET uploaded_to_web = :v",
            ExpressionAttributeValues={":v": True},
        )


# ---------- Rainworx API --------------------

class RainworxAPI:
    def __init__(self):
        self.headers = {
            "Authorization": f"RWX_BASIC {USERNAME}:{PASSWORD}",
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "Mozilla/5.0",
            "Host": "vehiculoschocados.cl",
        }
        self.media_headers = {
            "Authorization": f"RWX_BASIC {USERNAME}:{PASSWORD}",
            "User-Agent": "Mozilla/5.0",
        }

    def build_payload_from_item(self, item: dict) -> dict:
        fields = item.get("fields", {})

        raw_price = item.get("suggested_price", 0)
        price_reference = format_clp(raw_price)
        title = item.get("showName", "Sin título")

        items_payload = {
            "CategoryID": "173261",
            "EventID": "09693516",
            "ListingType": "Auction",
            "Currency": "CLP",
            "SaveAsDraft": "true",
            "LotNumber": item.get("stock_number", ""),
            "Title": title,
            "Subtitle": title,
            "Price": "1",
            "IsTaxable": "True",
            "AllCategories": "50,27,9,173261",
            "Description": f"""
                <p>{title}</p><br/>
                <div style="background:#ffe9b3;padding:10px;border-radius:8px;
                font-size:20px;font-weight:bold;color:#c0392b;text-align:center;">
                Precio Promedio Publicación Modelo: ${price_reference}
                </div>
            """,
        }

        FIELD_MAP = {
            # Core
            "VERSION": ("fields", "ver", ""),
            "MODELO": ("fields", "model", ""),
            "MARCA": ("fields", "make", ""),
            "LLAVES": ("fields", "lla", ""),
            "ANO": ("fields", "year", ""),
            "COLOR": ("fields", "exterior_color", ""),
            "CILINDRADA": ("item", "cylinder_capacity", ""),
            "COMBUSTIBLE": ("item", "fuelTypeName", ""),

            # Ownership & docs
            "UNICO PROPIETARIO": ("fields", "unico_propietario", ""),
            "RUT PROPIETARIO ANTERIOR": ("fields", "rpa", ""),
            "NOMBRE PROPIETARIO ANTERIOR": ("fields", "npa", ""),
            "PATENTE": ("fields", "ppu", ""),
            "TAG": ("fields", "tag", ""),

            # Vehicle identifiers
            "NRO VIN": ("fields", "n_de_vin", ""),
            "NRO CHASIS": ("fields", "n_de_chasis", ""),
            "NRO MOTOR": ("fields", "ndm", ""),
            "NRO SERIE": ("fields", "nds", ""),

            # Usage & condition
            "KILOMETRAJE": ("fields", "mileage", ""),
            "ESTADO AIRBAGS": ("fields", "eda", ""),
            "SINIESTRO": ("fields", "n°s", ""),

            # Mechanical tests
            "PRUEBA BASICA MOTOR": ("fields", "pdm", ""),
            "PRUEBA BASICA DESPLAZAMIENTO": ("fields", "pdd", ""),

            # Transmission / type
            "TRANSMISION": ("fields", "transmission", ""),
            "TRACCION": ("fields", "drive_type", ""),
            "TIPO DE VEHICULO": ("fields", "trim", ""),
            "ARO": ("fields", "aro", ""),

            # Legal / admin
            "MULTAS DE TRANSITO": ("fields", "mul", ""),
            "SEGURO OBLIGATORIO VENCE": ("fields", "vso", ""),
            "PERMISO DE CIRCULACION VENCE": ("fields", "vpc", ""),
            "REV TECNICA O HOMOLOGACION VENCE": ("fields", "vrt", ""),

            # Location & logistics
            "UBICACION": ("fields", "ubi", ""),
            "Transportista": ("fields", "tra", ""),
            "Taller": ("fields", "tal", ""),
        }

        for rw_key, (src, key, default) in FIELD_MAP.items():
            value = item.get(key, default) if src == "item" else fields.get(key, default)
            items_payload[rw_key] = value

        items_payload["UNICO PROPIETARIO"] = to_bool(fields.get("unico_propietario"))
        items_payload["MULTAS DE TRANSITO"] = to_int(fields.get("mul"))
        items_payload["KILOMETRAJE"] = format_clp(fields.get("mileage", 0))


        payload = {
            "CultureUIName": "es",
            "CultureName": "es",
            "FBOUserName": USERNAME,
            "ActingUserName": USERNAME,
            "Items": items_payload,
            "Raw": None,
        }
        print(payload)
        return everything_to_string(payload)

    def create_listing(self, payload: dict) -> Tuple[Optional[str], bool, int]:
        resp = requests.post(
            LISTING_URL,
            headers=self.headers,
            data=json.dumps(payload),
            timeout=30,
        )

        # Print full response for debugging
        print("Rainworx create listing status:", resp.status_code)
        print("Rainworx create listing response:", resp.text)

        if resp.status_code in (200, 201):
            location = resp.headers.get("Location")
            if location:
                return location.rstrip("/").split("/")[-1], False, resp.status_code

        try:
            data = resp.json()
        except Exception:
            return None, False, resp.status_code

        if any("LotNumber_Exists" in str(d) for d in data.get("Details", [])):
            return None, True, resp.status_code

        return None, False, resp.status_code

    def get_images(self, item: dict) -> list[str]:
        gallery = item.get("gallery", {})
        if isinstance(gallery, str):
            gallery = ast.literal_eval(gallery)

        urls = []
        for section in gallery.values():
            for img in section.get("image_url", []):
                if img.get("url"):
                    urls.append(img["url"])
        return urls[:10]

    def upload_image(self, img_url: str, idx: int) -> Optional[str]:
        r = requests.get(img_url, stream=True, timeout=30)
        r.raise_for_status()

        files = {"MyFile": (f"img_{idx}.jpg", io.BytesIO(r.content))}
        data = {"context": "UploadListingImage"}

        up = requests.post(
            f"{BASE_URL}/api/media",
            headers=self.media_headers,
            files=files,
            data=data,
        )
        up.raise_for_status()

        res = up.json()
        return res[0]["GUID"] if res else None

    def assign_image(self, listing_id: str, guid: str, idx: int):
        payload = everything_to_string({
            "CultureUIName": "es",
            "CultureName": "es",
            "FBOUserName": USERNAME,
            "ActingUserName": USERNAME,
            "Items": {
                "ListingID": listing_id,
                f"media_guid_{guid}": guid,
                f"media_ordr_{guid}": str(idx),
            },
        })

        requests.put(
            LISTING_URL,
            headers={**self.media_headers, "Content-Type": "application/json"},
            data=json.dumps(payload),
        )


# ---------- Main process --------------------

def process_items():
    repo = RainworxRepository(table)
    api = RainworxAPI()

    items = repo.get_items()

    for item in items:
        stock = item.get("stock_number")
        if not stock:
            print("Skipping item with no stock_number")
            continue

        print(f"\n--- Processing stock {stock} ---")

        payload = api.build_payload_from_item(item)

        listing_id, exists, status_code = api.create_listing(payload)

        # SUCCESS: Listing created or accepted
        if status_code in (200, 201):
            print(f"Listing request successful for {stock} (status {status_code})")

            if listing_id:
                print(f"Listing ID: {listing_id}")

                # Upload images
                for idx, img in enumerate(api.get_images(item)):
                    try:
                        guid = api.upload_image(img, idx)
                        if guid:
                            api.assign_image(listing_id, guid, idx)
                            print(f"Image {idx} uploaded and assigned (GUID {guid})")
                    except Exception as e:
                        print(f"Image {idx} failed for {stock}: {e}")

            repo.mark_uploaded(stock)
            print(f"Stock {stock} marked as uploaded_to_web")

        # EXISTS: Lot number already exists
        elif exists:
            print(f"Stock {stock} already exists in Rainworx")
            repo.mark_uploaded(stock)
            print(f"Stock {stock} marked as uploaded_to_web (exists)")

        # FAILURE: Do not mark uploaded
        else:
            print(
                f"FAILED to upload stock {stock} | "
                f"HTTP status: {status_code}"
            )
            print("Item will be retried on next run")




# ---------- Lambda handler ------------------

def lambda_handler(event, context):
    process_items()
    return {"status": "ok"}
