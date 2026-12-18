# Avisos de terceros

- **Qwen3-4B-Instruct-2507**: © Qwen Team / Alibaba Cloud. Licencia Apache 2.0.
  Model card: https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507
  Los pesos no se distribuyen en este repositorio; se descargan con
  `scripts/u5/descargar_modelo.py` y se convierten con
  `scripts/u5/convertir_modelo.sh`.
- **OpenVINO / OpenVINO GenAI / OpenVINO Tokenizers**: © Intel Corporation.
  Licencia Apache 2.0. Versiones fijadas en `requirements-u5.txt`.
- **Pydantic**: © Pydantic Services Inc. y contribuyentes. Licencia MIT.
- **PyYAML**: © Kirill Simonov y contribuyentes. Licencia MIT.
- **psutil**: © Giampaolo Rodola. Licencia BSD-3-Clause.
- **NumPy**, **openvino-telemetry**, **huggingface_hub** y demás dependencias
  transitivas: licencias y versiones en `sbom.cdx.json`.

Las dependencias de desarrollo (`optimum-intel`, `transformers`, `torch`,
`huggingface_hub`) solo se usan para descargar/conversionar y no forman parte
del runtime de la carpeta limpia. Ver requisitos separados.
