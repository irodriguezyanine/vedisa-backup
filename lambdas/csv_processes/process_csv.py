import boto3
import os
import pandas as pd
import io
import json
import openpyxl

#---------- AWS Clients ----------
s3_client = boto3.client('s3')
lambda_client = boto3.client('lambda')
dynamo = boto3.resource('dynamodb', region_name='us-east-1')
RAINWORX_LAMBDA = os.environ.get("RAINWORX_FUNCTION_NAME")

#---------- vars environment -----
PRODUCTS_TABLE = os.environ.get("PRODUCTS_TABLE")

PROCESSED_BUCKET = "vedisa-vehiculos"
PREFIX = ""

class CsvProcessor:
    def __init__(self, bucket: str, PREFIX: str):
        self.bucket = bucket
        self.PREFIX = PREFIX

    def get_last_file(self) -> str:
        response = s3_client.list_objects_v2(Bucket=self.bucket, Prefix=self.PREFIX)  

        contents = response.get("Contents", [])
        if not contents:
            print("No files found in the specified bucket and prefix.")
            return None
        
        last_objet = max(response['Contents'], key=lambda x: x['LastModified'])
        file_key = last_objet['Key']

        return file_key
    
    def download_file(self, file_key: str) -> pd.DataFrame:
        response = s3_client.get_object(Bucket=self.bucket, Key=file_key)
        file_content = response['Body'].read()
        buffer = io.BytesIO(file_content)
        df = pd.read_excel(buffer)
        return df

    def clean_data(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.dropna(axis=1, how='all')
        df = df[df["PATENTE"].notna()]
        return df
    
    def filtrar_campos_validos(self, row_dict):
        limpio = {}
        for k, v in row_dict.items():
            # ignoramos NaN
            if pd.isna(v):
                continue
            # si string vacío → ignorar también
            if isinstance(v, str) and v.strip() == "":
                continue
            limpio[k] = v

        limpio["processed_2"] = True
        return limpio


class DynamoDBHandler:
    def __init__(self, dynamo_resource):
        self.table = dynamo_resource.Table(PRODUCTS_TABLE)

    def replace_inner_spaces(self, text: str):
        stripped = text.strip()
        if not stripped:
            return text

        replaced = stripped.replace(" ", "_")

        start = len(text) - len(text.lstrip())
        end = len(text) - len(text.rstrip())

        return " " * start + replaced + " " * end


    def normalizar_placeholder(self, nombre: str):
        # Replace ONLY inner spaces with _
        limpio = self.replace_inner_spaces(nombre)

        # Remove leading/trailing spaces AFTER replacement
        limpio = limpio.strip()

        # Keep only alphanumeric and _
        limpio = ''.join(c for c in limpio if c.isalnum() or c == "_")

        return limpio.upper()

    def actualizar_por_patente(self, patente: str, campos: dict):
        if not campos:
            return

        expr_names = {}
        expr_values = {}
        set_expr_parts = []

        for k, v in campos.items():
            placeholder = self.normalizar_placeholder(k)

            expr_names[f"#{placeholder}"] = k  # original attribute name in DynamoDB
            expr_values[f":{placeholder}"] = v
            set_expr_parts.append(f"#{placeholder} = :{placeholder}")

        set_expr = ", ".join(set_expr_parts)

        self.table.update_item(
            Key={"stock_number": patente},
            UpdateExpression=f"SET {set_expr}",
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
        )

def lambda_handler(event, context):
    get_processor = CsvProcessor(PROCESSED_BUCKET, PREFIX)
    file_key = get_processor.get_last_file()
    dynamo_handler = DynamoDBHandler(dynamo)
    if not file_key:
        print("No se encontró ningún archivo para procesar.")
        return
    
    df = get_processor.download_file(file_key)
    df_limpio = get_processor.clean_data(df)

    for _, row in df_limpio.iterrows():
        patente = row["PATENTE"]
        row_dict = row.to_dict()
        row_dict.pop("PATENTE")  

        campos_a_actualizar = get_processor.filtrar_campos_validos(row_dict)

        if campos_a_actualizar:
            
            dynamo_handler.actualizar_por_patente(patente, campos_a_actualizar)
            print(f"Actualizado {patente} con {campos_a_actualizar}")

    
    lambda_client.invoke(
    FunctionName=RAINWORX_LAMBDA,
    InvocationType="Event",
    Payload=json.dumps({"source": "process_csv"}).encode("utf-8")
    )