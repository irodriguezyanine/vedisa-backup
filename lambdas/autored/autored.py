import json
import requests
import boto3
import os
from boto3.dynamodb.conditions import Attr


URL = "https://app.autored.cl/api/v1/license_plate_data"
URL_PRICE = "https://app.autored.cl/api/v1/suggested_price"
NEW_ENDPOINT = "https://app.autored.cl/api/v2/Vehicles/info"
AUTH_LINK  = "https://app.autored.cl/api/v2/auth/login"

HEADERS = {
    "token": "88SSanhPeRjaKTAw4Bcq",  # <-- poné tu token real
    "email": "irodriguez@vedisaremates.cl",  # <-- poné tu email real
}
HEADERS_JSON = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
PAYLOAD = {
    "password": HEADERS["token"],
    "email": HEADERS["email"],  # <-- poné tu email real
}

DYNAMO_TABLE_NAME =  os.environ.get("PRODUCTS_TABLE")  # misma tabla donde guardaste los productos de Glo3D


lambda_client = boto3.client("lambda")
PROCESS_FUNCTION_NAME = os.environ["PROCESS_FUNCTION_NAME"]

# -----------------------------
# Autored API
# -----------------------------
class AutoredAPI:
    """
    Representa la conexión con la API de Autored para obtener información de vehículos.
    """

    def __init__(self, email, token, url_license, url_price, headers_json, payload, auth_link, new_endpoint):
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
        r = requests.post(self.AUTH_LINK, json=self.PAYLOAD, headers=self.HEADERS_JSON)
        accessToken = r.json()["accessToken"]
        return accessToken



    def update_session_headers(self):
        self.session.headers.update({
            "email": self.email,
            "token": self.token,
            "User-Agent": "GlueClient/1.0"
        })

    def get_info(self, license_plate: str):
        files = {
            'license_plate': (None, license_plate),
        }
        response = self.session.post(self.URL, files=files)

        print("get_info status:", response.status_code)
        if response.status_code == 200:
            return response.json()
        else:
            return None

    def get_info_motor(self, license_plate: str, token: str):
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"

        }
        payload = {"licensePlate": license_plate}
        r = requests.get(self.NEW_ENDPOINT, headers=headers, params=payload)
        if r.status_code == 200:
            return r.json()
        else:
            return None



    def get_price(self, brand_id, model_id, version_id, request_id, year):
        files = {
            'brand_id': (None, str(brand_id)),
            'model_id': (None, str(model_id)),
            'version_id': (None, str(version_id)),
            'request_id': (None, str(request_id)),
            'year': (None, str(year)),
        }

        response = self.session.post(self.URL_PRICE, files=files)

        print("get_price status:", response.status_code)
        if response.status_code == 200:
            return response.json()
        else:
            return None


# -----------------------------
# Repositorio DynamoDB
# -----------------------------
class Glo3DDynamoRepository:
    """
    Maneja lectura/escritura de productos en DynamoDB.
    """

    def __init__(self, table_name: str = DYNAMO_TABLE_NAME):
        dynamodb = boto3.resource("dynamodb")
        self.table = dynamodb.Table(table_name)

    def get_unprocessed_items(self, limit: int = 10):
        """
        Devuelve items que NO están procesados (processed=False o sin atributo).
        Hace un scan con FilterExpression.
        """
        filter_expr = (Attr("processed").eq(False) | Attr("processed").not_exists())
        params = {
            "FilterExpression": filter_expr
        }

        items = []
        while True:
            resp = self.table.scan(**params)
            items.extend(resp.get("Items", []))

            if limit and len(items) >= limit:
                items = items[:limit]
                break

            last_key = resp.get("LastEvaluatedKey")
            if not last_key:
                break

            params["ExclusiveStartKey"] = last_key

        return items

    def update_item_with_processed_flag(self, stock_number: str, updates: dict):
        """
        Actualiza el item en Dynamo agregando/actualizando campos
        y marcando processed=True.
        """
        update_expr_parts = []
        expr_attr_values = {}
        expr_attr_names = {}

        # Campos a actualizar
        for key, value in updates.items():
            placeholder_name = f"#{key}"
            placeholder_value = f":{key}"
            update_expr_parts.append(f"{placeholder_name} = {placeholder_value}")
            expr_attr_names[placeholder_name] = key
            expr_attr_values[placeholder_value] = value

        # bandera processed = True
        update_expr_parts.append("#processed = :processed")
        expr_attr_names["#processed"] = "processed"
        expr_attr_values[":processed"] = True

        update_expr = "SET " + ", ".join(update_expr_parts)

        self.table.update_item(
            Key={"stock_number": stock_number},  # asumimos que la PK de la tabla es 'id'
            UpdateExpression=update_expr,
            ExpressionAttributeNames=expr_attr_names,
            ExpressionAttributeValues=expr_attr_values,
        )


# -----------------------------
# Proceso principal Autored
# -----------------------------
class ProcessAutored:
    """
    Procesa los productos de Dynamo contra la API de Autored, y actualiza Dynamo.
    """

    def __init__(self, repo: Glo3DDynamoRepository):
        self.repo = repo
        self.api = AutoredAPI(
            email=HEADERS["email"],
            token=HEADERS["token"],
            url_license=URL,
            url_price=URL_PRICE,
            headers_json=HEADERS_JSON,
            auth_link=AUTH_LINK,
            payload=PAYLOAD,
            new_endpoint=NEW_ENDPOINT
        )

    def process(self, limit: int | None = None):
        """
        - Obtiene ítems NO procesados desde Dynamo.
        - Para cada ítem:
            - llama a get_info (por patente / stock_number)
            - llama a get_price si tiene datos suficientes
            - actualiza el item en Dynamo con los nuevos campos y marca processed=True
        """
        items = self.repo.get_unprocessed_items(limit=limit)
        total = len(items)
        print(f"Encontrados {total} items no procesados en Dynamo.")

        if total == 0:
            return

        self.api.update_session_headers()


        contador = 0
        for item in items:
            contador += 1
            print(f"Procesando Auto {contador} de {total}")

            stock_number = str(item["stock_number"])  # clave primaria en Dynamo
            license_plate = str(item.get("stock_number", "")).strip()

            if not license_plate or license_plate.lower() in ("nan", "none"):
                print(f"Saltando item {stock_number}: license_plate vacío o inválido.")
                # Podrías opcionalmente marcarlo como processed=True para no volver a intentar.
                continue


            updates = {}

            # 1) get_info
            info = self.api.get_info(license_plate)
            token = self.api.token_auth()
            #get new info
            info_motor = self.api.get_info_motor(license_plate, token)
            if info_motor:
                updates["NRO_MOTOR"] = info_motor["engine_number"]
                updates["COMBUSTIBLE"] = info_motor["fuel_type"]
                updates["PATENTE"] = info_motor["license_plate"]
                updates["model_image"] = info_motor["model_image"]
                updates["model_url"] = info_motor["model_url"]
                updates["TRACCION"] = info_motor["traction"]
                updates["TRANSMISION"] = info_motor["transmission"]
                updates["VERSION"] = info_motor["version_name"]
                updates["NRO_VIN"] = info_motor["vin"]

            if info:
                updates["brand_id"] = info.get("brand_id", "")
                updates["model_id"] = info.get("model_id", "")
                updates["version_id"] = info.get("version_id", "")
                updates["request_id"] = info.get("request_id", "")
                updates["MARCA"] = info.get("brand_name", "")
                updates["COLOR"] = info.get("color", "")
                updates["CILINDRADA"] = info.get("cylinder_capacity", "")
                updates["MODELO"] = info.get("model_name", "")
                updates["showName"] = info.get("showName", "")
                updates["TIPO_DE_VEHICULO"] = info.get("vehicle_type", "")
                updates["ANO"] = info.get("year", "")

                # 2) get_price si tiene datos suficientes
                brand_id = info.get("brand_id")
                model_id = info.get("model_id")
                version_id = info.get("version_id")
                request_id = info.get("request_id")
                year = info.get("year")

                if all([brand_id, model_id, version_id, request_id, year]):
                    price_resp = self.api.get_price(
                        brand_id=brand_id,
                        model_id=model_id,
                        version_id=version_id,
                        request_id=request_id,
                        year=year,
                    )
                    if price_resp:
                        # depende de cómo venga la API; acá supongo que trae 'suggested_price'
                        # directamente en el nivel raíz
                        updates["suggested_price"] = price_resp.get("publication", {}).get("suggested_price", "")
                else:
                    print(f"No hay datos suficientes para precio en item {stock_number}.")
            else:
                print(f"No se obtuvo info para la patente {license_plate} (item {stock_number}).")

            # 3) Actualizar en Dynamo y marcar processed=True
            if updates:
                self.repo.update_item_with_processed_flag(stock_number=stock_number, updates=updates)
                print(f"Item {stock_number} actualizado y marcado como processed=True.")
            else:
                # Podés decidir si igual lo marcás como processed=True para no reintentar
                self.repo.update_item_with_processed_flag(stock_number=stock_number, updates={})
                print(f"Item {stock_number} sin updates. Podés decidir si lo marcás o no como procesado.")


# -----------------------------
# main (para pruebas locales)
# -----------------------------
def lambda_handler(event, context):
    repo = Glo3DDynamoRepository(table_name=DYNAMO_TABLE_NAME)
    processor = ProcessAutored(repo=repo)

    # podés limitar cuántos procesa por corrida (por ej. en Glue/Lambda)
    processor.process(limit=None)  # None = todos los no procesados
    print("Llamando a Rainworx Lambda para siguiente paso...")
    lambda_client.invoke(
    FunctionName=PROCESS_FUNCTION_NAME,
    InvocationType="Event",
    Payload=json.dumps({"source": "autored"}).encode("utf-8")
    )

