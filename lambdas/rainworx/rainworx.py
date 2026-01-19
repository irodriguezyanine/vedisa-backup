from typing import Dict, List, Optional
import requests
import json
import os
import io
import boto3
import ast
from datetime import datetime
from boto3.dynamodb.conditions import Attr


#---------- config Rainworx ----------------

base_url = "https://www.vehiculoschocados.cl"
url = f"{base_url}/api/listing"

username = "vedisaremates"
password = "vedisa8620"


#---------- config DynamoDB -----------------

dynamo = boto3.resource('dynamodb', region_name='us-east-1')
table_name = os.environ.get("PRODUCTS_TABLE")
table = dynamo.Table(table_name)

class RainworxRepository:
    """
    Maneja lectura/escritura de productos en DynamoDB.
    """
    def __init__(self, table_dynamo):
        self.table = table_dynamo
        
    def get_items(self, limit: int = 10)-> list[dict]:
        filter_expr = (
        Attr("processed").eq(True) &
        (Attr("uploaded_to_web").not_exists() | Attr("uploaded_to_web").eq(False))
        )

        items: List[Dict] = []
        last_evaluated_key: Optional[Dict] = None
        while len(items) < limit:
            scan_kwargs = {
                "FilterExpression": filter_expr,
                "Limit": 20,  # cantidad de ítems crudos por página
            }
            if last_evaluated_key:
                scan_kwargs["ExclusiveStartKey"] = last_evaluated_key

            response = self.table.scan(**scan_kwargs)

            page_items = response.get("Items", [])
            if page_items:
                items.extend(page_items)

            last_evaluated_key = response.get("LastEvaluatedKey", None)

            # Si no hay más páginas en la tabla, cortamos
            if not last_evaluated_key:
                break

        # Devolvés solo hasta el máximo pedido
        return items[:limit]

    def put_flag_uploaded(self, stock_number: str):
        self.table.update_item(
            Key={"stock_number": stock_number},
            UpdateExpression="SET uploaded_to_web = :val1",
            ExpressionAttributeValues={":val1": True}
        )
    

class Rainworx_API:
    def __init__(self, URL: str, username: str, password: str):
        self.base_url = URL
        self.headers ={
            "Authorization": f"RWX_BASIC {username}:{password}",   # RAW, no encoding
            "Content-Type": "application/json; charset=utf-8",
            "Host": "vehiculoschocados.cl",
            "User-Agent": "Mozilla/5.0"
        }
        self.username = username
        self.session = requests.Session()
        self.media_headers = {
            "Authorization": f"RWX_BASIC {username}:{password}",
            "User-Agent": "Mozilla/5.0"
        }

    def init_session(self):
        self.session.headers.update(self.headers)

    def build_payload(self, titulo: str, precio_publicacion: float, patente: str, subtitle: str,
            marca: str, modelo: str, year: int, color: str, foto3d: str, cilindrada: int, tipo_vehiculo: str,
            ubicacion: str, transmision: str, traccion: str, rut_verificador: str,  rut_prop_ant: str, patente_verifier: str,
            nro_vin: str, nro_serie: str, nro_motor: str, nro_chasis: str, nombre_prop_ant: str, combustible: str, descripcion: str,
            unico_propietario: bool, kilometraje: str, version: str, pbm: str, pbd: str, estado_airbags: str, mdt: str) -> dict:
        payload = {
        "CultureUIName": "es",
        "CultureName": "es",
        "FBOUserName": self.username,
        "ActingUserName": self.username,

        "Items": {
            "CategoryID": "173261",
            "StoreID": "",
            "EventID": "09693516",
            "ListingType": "Auction",
            "Currency": "CLP",
            "LineageString": "Category D",
            "SaveAsDraft": "true",
            "LotNumber": f"{patente}", #patente
            "Title": f"{titulo}", #titulo
            "Subtitle": f"{subtitle}", #glo3d
            "Description": f"""<p>{titulo}</p></br>
                                <div style="
                                    background:#ffe9b3;
                                    padding:10px 15px;
                                    border-radius:8px;
                                    font-size:20px;
                                    font-weight:bold;
                                    color:#c0392b;
                                    text-align:center;
                                    border:2px solid #f39c12;
                                ">
                                Precio Referencial Publicación: ${precio_publicacion}
                                </div>
                                </br></br>{descripcion}""", #descripcion
            "Price": "1",
            "IsTaxable": "True",
            "AllCategories": "50,27,9,173261",

            # Add custom fields now that auth works:
            "PATENTE": f"{patente}",
            "MARCA": f"{marca}",
            "MODELO": f"{modelo}",
            "LLAVES": True, #harcodeado
            "ANO": f"{year}",
            "COLOR": f"{color}",
            "FOTO3D": f"{foto3d}",
            "CILINDRADA": f"{cilindrada}",
            "TIPO DE VEHICULO": f"{tipo_vehiculo}",
            "CONDICIONADO": True, #harcodeado
            "UNICO PROPIETARIO": unico_propietario, #harcodeado
            "UBICACION": f"{ubicacion}",
            "TRANSMISION": f"{transmision}",
            "TRACCION": f"{traccion}",
            "RUT Verificador": f"{rut_verificador}",
            "RUT PROPIETARIO ANTERIOR": f"{rut_prop_ant}",
            "Patente Verifier": f"{patente_verifier}",
            "NRO VIN": f"{nro_vin}",
            "NRO SERIE": f"{nro_serie}",
            "NRO MOTOR": f"{nro_motor}",
            "NRO CHASIS": f"{nro_chasis}",
            "NOMBRE PROPIETARIO ANTERIOR": f"{nombre_prop_ant}",
            "COMBUSTIBLE": f"{combustible}",
            "KILOMETRAJE":f"{kilometraje}",
            "VERSION":f"{version}",
            "PRUEBA BASICA MOTOR":f"{pbm}",
            "PRUEBA BASICA DESPLAZAMIENTO":f"{pbd}",
            "ESTADO AIRBAGS":f"{estado_airbags}",
            "MULTAS DE TRANSITO":f"{mdt}",
        },

            "Raw": None
        }
    
        return payload

    def process_put_item(self, payload: dict) -> str:
        try:
            response = requests.post(url, headers=self.headers, data=json.dumps(payload))

            print("STATUS:", response.status_code)
            print("RESPONSE:", response.text)
            print(response.content)
            location = response.headers.get("Location")
            print("LOCATION HEADER:", location)
            
            if response.status_code == 201:
                if location:
                    listing_id = location.rstrip("/").split("/")[-1]
                    print("EXTRACTED listing_id:", listing_id)
                    return listing_id, False
                else:
                    print("No Location header returned!")
                    return None, False

            try:
                data = response.json()
            except ValueError:
                data = {}

            details = data.get("Details", [])
            # Details suele ser una lista de strings
            if any("LotNumber_Exists" in str(d) for d in details):
                print("[INFO] El LotNumber ya existe en Rainworx")
                return None, True

            # Otros errores
            print("[ERROR] Error inesperado al crear listing")
            return None, False

        except requests.RequestException as e:
            print(f"Request failed: {e}")

            return None, False

    
    def get_images(self, item: dict) -> list[str]:
        url_images = []
        images_item = item.get("gallery", [])

        if type(images_item) == str:
            images = ast.literal_eval(images_item)
        else:
            images = images_item
        
        for section_data in images.values():
            image_list  = section_data.get("image_url", [])
            for img in image_list:
                url = img.get("url")
                if url:
                    url_images.append(url)
        
        if len(url_images) > 10:
            url_images = url_images[:10]

        return url_images
    

    def download_image(self, url_image: str, nro_image: int) -> str:

        if not isinstance(url_image, str) or not url_image:
            print(f"[WARN] URL inválida para imagen {nro_image}: {url_image!r}")
            return None
        response = requests.get(url_image, stream=True)
        response.raise_for_status()

        img_buffer = io.BytesIO()
        for chunk in response.iter_content(chunk_size=1024):
            img_buffer.write(chunk)
        
        img_buffer.seek(0)

        media_upload_url = f"{base_url}/api/media"
        files = {"MyFile": (f"image_{nro_image}.jpg", img_buffer)}
        data = {"context": "UploadListingImage"}

        upload_response = requests.post(media_upload_url, headers=self.media_headers, files=files, data=data)
        upload_response.raise_for_status()

        # Extract GUID from first element in the returned list
        media_list = upload_response.json()
        if not media_list:
            print(f"[WARN] La API de media no devolvió lista para imagen {nro_image}")
            return None
        return media_list[0].get("GUID")
    
    def asign_images_to_item(self, media_guid: str, listing_id: str, nro_image: int):
        listing_update_url = f"{base_url}/api/listing"
        payload = {
            "CultureUIName": "es",
            "CultureName": "es",
            "FBOUserName": username,
            "ActingUserName": username,
            "Items": {
                "ListingID": f"{listing_id}",
                f"media_guid_{media_guid}": media_guid,
                f"media_ordr_{media_guid}": f"{nro_image}"  # primary image
            }
        }

        update_response = requests.put(
            listing_update_url,
            headers={**self.media_headers, "Content-Type": "application/json"},
            data=json.dumps(payload)
        )

def proccess_item():
    dynamo_Table = RainworxRepository(table)
    api_rainworx = Rainworx_API(url, username, password)
    items = dynamo_Table.get_items()
    print(f"Total de items a procesar: {len(items)}")
    for item in items:
        
        stock_number = item.get("stock_number")
        print(f"Processing item: {stock_number}")
        titulo = item.get("original_model_name", "Sin Título")
        precio_publicacion = item.get("suggested_price", "1000000")
        patente = stock_number
        subtitle = item.get("showName", "Glo3D Model")
        marca = item.get("brand_name", "Desconocida")
        modelo = item.get("model_name", "Desconocido")
        year = item.get("year", "2020")
        color = item.get("color", "Desconocido")
        foto3d = item.get("src", "No")
        cilindrada = item.get("cylinder_capacity", "0")
        tipo_vehiculo = item.get("vehicle_type", "Desconocido")
        prop_unic = item.get("UNICO_PROPIETARIO", True)
        if isinstance(prop_unic, str):
            prop_unic = ast.literal_eval(prop_unic)
        ubicacion = item.get("UBICACION", "Desconocida")
        transmision = item.get("TRANSMISION", "Desconocida")
        traccion = item.get("TRACCION", "Desconocida")
        rut_verificador = item.get("RUT_Verificador", "0")
        rut_prop_ant = item.get("RUT_PROPIETARIO_ANTERIOR", "0")
        patente_verifier = item.get("Patente_Verifier", "0")
        nro_vin = item.get("NRO_VIN", "0")
        nro_serie = item.get("NRO_SERIE", "0")
        nro_motor = item.get("NRO_MOTOR", "0")
        nro_chasis = item.get("NRO_CHASIS", "0")
        nom_prop_ant = item.get("NOMBRE_PROPIETARIO_ANTERIOR", "Desconocido")
        combustible = item.get("COMBUSTIBLE", "Desconocido")
        descripcion = item.get("Description", "Sin descripción disponible.")
        kilometraje= item.get("", "Sin descripción disponible.") # no lo veo en glo3d
        version= str,
        pbm= str,
        pbd= item.get("pdm", "Sin descripción disponible.")
        estado_airbags= str,
        mdt= str



        payload = api_rainworx.build_payload(titulo, precio_publicacion, patente, subtitle, marca, modelo, year, color, foto3d,
                                            cilindrada, tipo_vehiculo, ubicacion, transmision, traccion, rut_verificador, rut_prop_ant, patente_verifier,
                                            nro_vin, nro_serie, nro_motor, nro_chasis, nom_prop_ant, combustible,
                                            descripcion=descripcion, unico_propietario=prop_unic, kilometraje, version, pbm, pbd, estado_airbags, mdt)
        
        api_rainworx.init_session()
        listing_id, already_exists = api_rainworx.process_put_item(payload)

        if already_exists:
            print(f"[INFO] El producto {stock_number} ya existe en la web. Marcando como uploaded_to_web.")
            dynamo_Table.put_flag_uploaded(stock_number)
            continue
        # Process images
        if listing_id:
            url_images = api_rainworx.get_images(item)
            for idx, url_image in enumerate(url_images):
                print(f"donwloading image {idx+1} for item {stock_number}")
                media_guid = api_rainworx.download_image(url_image, idx)
                if media_guid:
                    api_rainworx.asign_images_to_item(media_guid, listing_id, idx)

            # Mark as uploaded
        dynamo_Table.put_flag_uploaded(stock_number)

def lambda_handler(event, context):
    proccess_item()

    print("Rainworx Lambda ejecutada (versión esqueleto)")
    return {"status": "ok"}