from decimal import Decimal
import requests
from requests.auth import HTTPBasicAuth
import json
import boto3
import os

#----------------------------------
# GLO3D - Configuracion API
#----------------------------------

url = "https://us-central1-glo3d-c338b.cloudfunctions.net/outbound/api/v1/inventory"

USERNAME = "jpmontero@vedisaremates.cl"
PASSWORD = "NrxhhQXO"

lambda_client = boto3.client("lambda")
AUTORED_FUNCTION_NAME = os.environ["AUTORED_FUNCTION_NAME"]

payload = {
    "captureType": "all",
    "responseType": "all",
    "privacy": "all",                 # si querés traer TODO sin filtrar por privacidad
    "includePromotionalPhotos": True, # si querés incluir fotos promocionales
    "includingInternalContents": False,
    "includingConditionInfo": False,
    "includeDescription": True,
    "limit": 1000                     # subí el límite para paginar más rápido (hasta 3000)
}

#----------------------------------
# DynamoDB - Configuracion
#----------------------------------
dynamo = boto3.resource('dynamodb', region_name='us-east-1')
table = os.environ.get("PRODUCTS_TABLE")
table_dy = dynamo.Table(table)

#----------------------------------
# GLO3D - Request API
#----------------------------------

def get_all_items()-> list:
    try:
        resp = requests.post(
            url,
            auth=HTTPBasicAuth(USERNAME, PASSWORD),
            json=payload, # Use json instead of data to send the payload as JSON
            timeout=30
        )

        if not resp.ok:
            print("Error:", resp.status_code, resp.text)
            resp.raise_for_status()

        body = json.loads(resp.text, parse_float=Decimal)

        return body.get("data", [])
    except requests.exceptions.Timeout as e:
        print("Request failed:", str(e))
        return []
    except requests.exceptions.RequestException as e:
        print("Request failed:", str(e))
        return []
    except Exception as e:
        print("An unexpected error occurred:", str(e))
        return []


def save_to_dynamo(items: list) -> None:
    print(f"Saving {len(items)} items to DynamoDB...")
    new_items = []

    existing_ids = get_item_stock_numbers(table_dy)

    if not items:
        print("No items to save.")
        return
    
    cant_continue = 1
    for item in items:

        if "stock_number" not in item:
            
            print(f"pass number {cant_continue}, no stock_number found")
            cant_continue += 1
            continue
        
        if item["stock_number"] not in existing_ids:
            new_items.append(item) 
        
    print(f"Total de new_items a guardar: {len(new_items)}")

    try:
        with table_dy.batch_writer() as batch:
            for item in new_items:
                batch.put_item(Item=item)
        print("Guardado en DynamoDB completado.")
    except Exception as e:
        print("Error saving to DynamoDB:", str(e)) 

def get_item_stock_numbers(table_dy):
    existing_ids = set()
    last_evaluated_key = None

    while True:
        scan_params = {
            "ProjectionExpression": "stock_number",
        }

        if last_evaluated_key:
            scan_params["ExclusiveStartKey"] = last_evaluated_key

        resp = table_dy.scan(**scan_params)

        for item in resp.get("Items", []):
            existing_ids.add(item["stock_number"])

        last_evaluated_key = resp.get("LastEvaluatedKey")

        # Si no hay LastEvaluatedKey, no quedan más páginas
        if not last_evaluated_key:
            break

    return existing_ids


def lambda_handler(event, context):
    try:
        print("get info from Glo3d API")
        items = get_all_items()

        print(f"Retrieved {len(items)} items from Glo3d API")
        print("saving to DynamoDB")
        save_to_dynamo(items)

        print("invoking Autored Lambda")
        lambda_client.invoke(
        FunctionName=AUTORED_FUNCTION_NAME,
        InvocationType="Event",
        Payload=json.dumps({"source": "glo3d"}).encode("utf-8")
        )

        return {
        'statusCode': 200,
        'body': json.dumps(f'Successfully saved {len(items)} items to DynamoDB.')
        }
    except Exception as e:
        print("Error during processing:", str(e))
        return {
            'statusCode': 500,
            'body': json.dumps('Error occurred: ' + str(e))
        }
    
    

