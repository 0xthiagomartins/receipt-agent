# Agente de Extração de Cupons para Google Sheets (via GPT)

> Um agente simples que recebe **fotos de cupons fiscais (NFC‑e/CF‑e)**, extrai os dados via **GPT com visão** e grava em uma aba do **Google Sheets** com **deduplicação por chave de acesso**.

---

## ⚙️ Visão Geral (Arquitetura)

```
Usuário -> (Upload da Foto) -> Agente -> GPT-4o (visão) -> JSON estruturado
                                              |
                                              v
                                       Validações/normalização
                                              |
                                              v
                                      Google Sheets (Append)
```

- **Entrada**: imagem de cupom (JPG/PNG/PDF).
- **Extração**: GPT‑4o (ou GPT‑4.1‑mini) com **json_schema**.
- **Regras**: normalização de valores e datas, **deduplicação** por `chave_acesso` (44 dígitos).
- **Saída**: nova linha no **Google Sheets**.

---

## 📋 Requisitos

1. **Conta OpenAI (paga)** com acesso a modelos com visão (ex.: `gpt-4o`).
2. **Projeto Google Cloud** com **Google Sheets API** habilitada.
3. **Service Account** com chave JSON baixada e **planilha compartilhada** com o e‑mail da SA.
4. **Python 3.10+** (ou Node.js, opcional) e dependências.

---

## 🗂️ Design da Planilha

Nome da Planilha (arquivo): **`Despesas Supermercado`**
Aba: **`Lancamentos`**
Colunas (ordem fixa):

1. `uuid` (gerado pelo agente: `yyyyMMdd-HHmmss-<hash>`)
2. `chave_acesso` (44 dígitos) **(primary key p/ dedupe)**
3. `cnpj_emissor`
4. `razao_social`
5. `data_emissao` (YYYY-MM-DD)
6. `hora_emissao` (HH:MM:SS)
7. `uf`
8. `numero_cupom` (COO/NumDoc)
9. `valor_total` (ponto decimal, ex.: 123.45)
10. `valor_desconto`
11. `meio_pagamento` (ex.: crédito, débito, pix, dinheiro)
12. `itens_json` (JSON com itens)
13. `observacoes`
14. `arquivo_origem` (nome/URL)
15. `inserido_em` (timestamp UTC)

**Formato dos itens (array):**

```json
[
  {
    "seq": 1,
    "descricao": "ARROZ TIPO 1 5KG",
    "ncm": "10063011",
    "qtd": 2,
    "un": "UN",
    "preco_unit": 18.75,
    "subtotal": 37.50
  }
]
```

---

## 🧩 JSON Schema para o LLM

> Usado com `response_format = { type: "json_schema", ... }`

```json
{
  "name": "cupom_schema",
  "schema": {
    "type": "object",
    "required": ["chave_acesso", "cnpj_emissor", "razao_social", "data_emissao", "valor_total", "itens"],
    "properties": {
      "chave_acesso": { "type": "string", "description": "44 dígitos" },
      "cnpj_emissor": { "type": "string" },
      "razao_social": { "type": "string" },
      "data_emissao": { "type": "string", "description": "YYYY-MM-DD" },
      "hora_emissao": { "type": ["string","null"] },
      "uf": { "type": ["string","null"] },
      "numero_cupom": { "type": ["string","null"] },
      "valor_total": { "type": "number" },
      "valor_desconto": { "type": ["number","null"] },
      "meio_pagamento": { "type": ["string","null"] },
      "itens": {
        "type": "array",
        "items": {
          "type": "object",
          "required": ["descricao", "qtd", "preco_unit", "subtotal"],
          "properties": {
            "seq": { "type": ["integer","null"] },
            "descricao": { "type": "string" },
            "ncm": { "type": ["string","null"] },
            "qtd": { "type": "number" },
            "un": { "type": ["string","null"] },
            "preco_unit": { "type": "number" },
            "subtotal": { "type": "number" }
          }
        }
      },
      "observacoes": { "type": ["string","null"] }
    },
    "additionalProperties": false
  },
  "strict": true
}
```

**Instruções ao modelo (resumo):**
- Retornar **apenas JSON válido** no schema.
- Datas em `YYYY-MM-DD`. Decimais com **ponto**.
- Tentar extrair **chave de acesso 44 dígitos** (do QR ou corpo).
- Se faltar campo, usar `null` (quando permitido).

---

## 🚀 Quickstart (Python)

### 1) Instalar dependências
```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install openai gspread google-auth python-dotenv
```

### 2) Variáveis de ambiente (`.env`)
```
OPENAI_API_KEY=sk-...
GOOGLE_CREDS_JSON=service_account.json
SHEET_NAME=Despesas Supermercado
WORKSHEET_NAME=Lancamentos
```

### 3) Credenciais do Google
- Crie um **Service Account** no Google Cloud (com Sheets API habilitada).
- Baixe o JSON e salve como `service_account.json` na raiz do projeto.
- **Compartilhe** a planilha com o e‑mail da Service Account (editor).

### 4) Código base (`src/agent.py`)

```python
import os, json, time, hashlib, re, datetime as dt
from openai import OpenAI
import gspread
from google.oauth2.service_account import Credentials
from dotenv import load_dotenv

load_dotenv()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
GOOGLE_CREDS_JSON = os.getenv("GOOGLE_CREDS_JSON", "service_account.json")
SHEET_NAME = os.getenv("SHEET_NAME", "Despesas Supermercado")
WORKSHEET_NAME = os.getenv("WORKSHEET_NAME", "Lancamentos")

client = OpenAI(api_key=OPENAI_API_KEY)

CUPOM_JSON_SCHEMA = {
  "name": "cupom_schema",
  "schema": {
    "type": "object",
    "required": ["chave_acesso","cnpj_emissor","razao_social","data_emissao","valor_total","itens"],
    "properties": {
      "chave_acesso": {"type":"string"},
      "cnpj_emissor": {"type":"string"},
      "razao_social": {"type":"string"},
      "data_emissao": {"type":"string"},
      "hora_emissao": {"type":["string","null"]},
      "uf": {"type":["string","null"]},
      "numero_cupom": {"type":["string","null"]},
      "valor_total": {"type":"number"},
      "valor_desconto": {"type":["number","null"]},
      "meio_pagamento": {"type":["string","null"]},
      "itens": {
        "type":"array",
        "items":{
          "type":"object",
          "required":["descricao","qtd","preco_unit","subtotal"],
          "properties":{
            "seq":{"type":["integer","null"]},
            "descricao":{"type":"string"},
            "ncm":{"type":["string","null"]},
            "qtd":{"type":"number"},
            "un":{"type":["string","null"]},
            "preco_unit":{"type":"number"},
            "subtotal":{"type":"number"}
          }
        }
      },
      "observacoes": {"type":["string","null"]}
    },
    "additionalProperties": False
  },
  "strict": True
}

def normalize_decimal(x):
    if x is None: return None
    s = str(x).strip().replace(" ", "").replace(",", ".")
    return float(s)

def is_44_digits(s):
    return bool(re.fullmatch(r"\d{44}", s or ""))

def extract_with_gpt(image_path_or_url: str):
    image_url = image_path_or_url if image_path_or_url.startswith("http") else f"file://{os.path.abspath(image_path_or_url)}"

    msgs = [
        {"role":"system","content":"Você extrai dados de cupons fiscais brasileiros (NFC-e/CF-e) e retorna JSON válido conforme o schema. Sem texto extra."},
        {"role":"user","content":[
            {"type":"input_text","text":"Extraia os campos do cupom. Se faltar algo, use null quando permitido. Datas em YYYY-MM-DD e montantes com ponto decimal."},
            {"type":"input_image","image_url":image_url}
        ]}
    ]

    resp = client.responses.create(
        model="gpt-4o",
        input=msgs,
        response_format={ "type": "json_schema", "json_schema": CUPOM_JSON_SCHEMA }
    )

    data = json.loads(resp.output[0].content[0].text)

    data["valor_total"] = normalize_decimal(data.get("valor_total"))
    if data.get("valor_desconto") is not None:
        data["valor_desconto"] = normalize_decimal(data["valor_desconto"])
    for it in data.get("itens", []):
        it["qtd"] = normalize_decimal(it.get("qtd"))
        it["preco_unit"] = normalize_decimal(it.get("preco_unit"))
        it["subtotal"] = normalize_decimal(it.get("subtotal"))

    return data

def make_uuid(chave, total):
    base = f"{chave}-{total}-{time.time()}"
    h = hashlib.sha1(base.encode()).hexdigest()[:8]
    return dt.datetime.utcnow().strftime("%Y%m%d-%H%M%S-") + h

def already_exists(ws, chave):
    if not is_44_digits(chave): return False
    try:
        col = ws.col_values(2)  # coluna chave_acesso
        return chave in col
    except Exception:
        return False

def append_to_sheet(ws, record, origem_path):
    row = [
        make_uuid(record.get("chave_acesso"), record.get("valor_total")),
        record.get("chave_acesso"),
        record.get("cnpj_emissor"),
        record.get("razao_social"),
        record.get("data_emissao"),
        record.get("hora_emissao"),
        record.get("uf"),
        record.get("numero_cupom"),
        record.get("valor_total"),
        record.get("valor_desconto"),
        record.get("meio_pagamento"),
        json.dumps(record.get("itens", []), ensure_ascii=False),
        record.get("observacoes"),
        origem_path,
        dt.datetime.utcnow().isoformat()
    ]
    ws.append_row(row, value_input_option="USER_ENTERED")

def get_ws():
    scopes = ["https://www.googleapis.com/auth/spreadsheets"]
    creds = Credentials.from_service_account_file(GOOGLE_CREDS_JSON, scopes=scopes)
    gc = gspread.authorize(creds)
    sh = gc.open(SHEET_NAME)
    return sh.worksheet(WORKSHEET_NAME)

def process_image(path_or_url):
    ws = get_ws()
    rec = extract_with_gpt(path_or_url)

    chave = rec.get("chave_acesso")
    if is_44_digits(chave) and already_exists(ws, chave):
        print("Cupom já registrado (mesma chave_acesso). Ignorando.")
        return {"ok": True, "dedupe": True}

    append_to_sheet(ws, rec, path_or_url)
    print("Inserido com sucesso.")
    return {"ok": True, "dedupe": False, "record": rec}

if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Uso: python src/agent.py <caminho_ou_url_da_imagem>")
        sys.exit(1)
    img = sys.argv[1]
    out = process_image(img)
    print(json.dumps(out, ensure_ascii=False, indent=2))
```

### 5) Rodar
```bash
python src/agent.py amostra_cupom.jpg
```

---

## 🧰 Alternativa: Google Apps Script (WebApp)

> Útil quando você quer **postar somente o JSON** no Sheets e manter a escrita no lado Google.

**`gas/webapp.gs`**:
```javascript
const SHEET_NAME = "Despesas Supermercado";
const TAB = "Lancamentos";

function doPost(e) {
  try {
    const body = JSON.parse(e.postData.contents);
    const sh = SpreadsheetApp.openByName(SHEET_NAME).getSheetByName(TAB);
    const now = new Date();

    const row = [
      makeUuid(body.chave_acesso, body.valor_total),
      body.chave_acesso || "",
      body.cnpj_emissor || "",
      body.razao_social || "",
      body.data_emissao || "",
      body.hora_emissao || "",
      body.uf || "",
      body.numero_cupom || "",
      body.valor_total || "",
      body.valor_desconto || "",
      body.meio_pagamento || "",
      JSON.stringify(body.itens || []),
      body.observacoes || "",
      body.arquivo_origem || "",
      now.toISOString()
    ];
    sh.appendRow(row);

    return ContentService.createTextOutput(JSON.stringify({ok:true}))
      .setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(JSON.stringify({ok:false, error: String(err)}))
      .setMimeType(ContentService.MimeType.JSON);
  }
}

function makeUuid(chave, total){
  const base = (chave||"") + "-" + (total||"") + "-" + new Date().getTime();
  const h = Utilities.base64EncodeWebSafe(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_1, base)).slice(0,8);
  return Utilities.formatDate(new Date(), "UTC", "yyyyMMdd-HHmmss-") + h;
}
```

- **Implantação**: Publicar como **Web App** (executar como *Você*, acesso *Qualquer pessoa com link*).
- **Teste**:
```bash
curl -X POST <SUA_WEBAPP_URL> \
  -H "Content-Type: application/json" \
  -d '{"chave_acesso":"123...","cnpj_emissor":"00.000.000/0000-00","razao_social":"MERCADO X","data_emissao":"2025-08-20","valor_total":123.45,"itens":[{"descricao":"ARROZ","qtd":1,"preco_unit":10,"subtotal":10}]}' 
```

---

## 🧪 Qualidade & Validações

- **Deduplicação**: checa a coluna `chave_acesso` (44 dígitos).
- **Coerência**: comparar `valor_total` vs. soma de `itens.subtotal` (permitir divergências pequenas por arredondamento; registrar aviso em `observacoes`).
- **Normalização**: datas `YYYY-MM-DD`; decimais com **ponto**.
- **Logs**: guardar imagem/JSON (ex.: no Drive) e registrar timestamp em `inserido_em`.

---

## 🔐 Segurança & Privacidade

- Cupom pode conter **CPF do consumidor**. Caso não seja necessário, **remova/ofusque** antes de gravar.
- Mantenha a chave `service_account.json` fora do Git; use **variáveis de ambiente** ou secrets na CI/CD.
- Limite o acesso de escrita da SA somente à planilha necessária.

---

## 🧭 Troubleshooting

- **403/404 no Sheets**: o e‑mail da Service Account **não** tem acesso à planilha. Compartilhe com permissão de **Editor**.
- **429/503 na OpenAI**: implemente **retry exponencial**.
- **Chave de acesso ausente**: foto sem QR ou com baixa qualidade → usar heurística de duplicidade (`cnpj+data+total`).
- **Moedas com vírgula**: o código normaliza vírgula→ponto.

---

## 🗺️ Roadmap (opcional)

- **Classificação de itens** por categorias (LLM + dicionário próprio).
- **Bot WhatsApp/Telegram**: ingestão via mensagem, retorno com link da linha criada.
- **Dashboard** (Looker Studio/Metabase/Vizro): gastos por mês/loja/categoria.

---

## 📁 Estrutura sugerida do repositório

```
receipts-to-sheets/
├─ src/
│  ├─ agent.py
│  └─ __init__.py
├─ gas/
│  └─ webapp.gs
├─ .env.example
├─ requirements.txt
└─ README.md
```

**`.env.example`**
```
OPENAI_API_KEY=
GOOGLE_CREDS_JSON=service_account.json
SHEET_NAME=Despesas Supermercado
WORKSHEET_NAME=Lancamentos
```

**`requirements.txt`**
```
openai
gspread
google-auth
python-dotenv
```

---

## 📝 Licença

MIT (ajuste conforme política interna do projeto).

---

### Contato & Manutenção
- **Owner**: (preencher)
- **Ambientes**: dev / prod (opcional)
- **CI/CD**: (opcional – GitHub Actions para lint/test/deploy)
