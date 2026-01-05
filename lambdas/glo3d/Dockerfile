# Imagen base oficial de Lambda para Python 3.12
FROM public.ecr.aws/lambda/python:3.12

# Copiamos requirements y las dependencias
COPY requirements.txt ./
RUN pip install -r requirements.txt

# Copiamos el código de la Lambda
COPY glo3d.py ./glo3d.py

# (Opcional) copiar otros módulos si tenés más archivos .py
# COPY src/ ./src/

# Handler: glo3d.lambda_handler  -> función lambda_handler en glo3d.py
CMD ["glo3d.lambda_handler"]