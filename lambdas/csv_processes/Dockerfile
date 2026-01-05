# Imagen base oficial de Lambda para Python 3.12
FROM public.ecr.aws/lambda/python:3.12

# Copiamos requirements y las dependencias
COPY requirements.txt ./
RUN pip install -r requirements.txt

# Copiamos el código de la Lambda
COPY process_csv.py ./process_csv.py

# (Opcional) copiar otros módulos si tenés más archivos .py
# COPY src/ ./src/

# Handler: process_csv.lambda_handler  -> función lambda_handler en process_csv.py
CMD ["process_csv.lambda_handler"]