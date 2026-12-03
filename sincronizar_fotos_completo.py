
import os
import requests
from pathlib import Path
from ftplib import FTP_TLS
from io import BytesIO
from PIL import Image

BASE_API = "https://erp.dbsoftware.com.br/api/v1"
PASTA_FOTOS = Path("static") / "fotos"
PER_PAGE = 100
LIMITE_TESTE = 100000

TOKEN = os.getenv("DBSOFTWARE_TOKEN")

FTP_HOST = os.getenv("FTP_HOST")
FTP_USER = os.getenv("FTP_USER")
FTP_PASS = os.getenv("FTP_PASS")
FTP_PORT = int(os.getenv("FTP_PORT", "21"))
FTP_DIR = os.getenv("FTP_DIR", "/")

if not TOKEN:
    raise SystemExit("ERRO: DBSOFTWARE_TOKEN não configurado.")

if not all([FTP_HOST, FTP_USER, FTP_PASS]):
    raise SystemExit("ERRO: configurações FTP incompletas.")

PASTA_FOTOS.mkdir(parents=True, exist_ok=True)

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/json"
}

sessao = requests.Session()
sessao.headers.update(HEADERS)


def conectar_ftp():
    ftp = FTP_TLS(timeout=60)
    ftp.connect(FTP_HOST, FTP_PORT)
    ftp.login(FTP_USER, FTP_PASS)
    ftp.prot_p()
    ftp.cwd(FTP_DIR)

    print("Conexão FTPS estabelecida com o cPanel.", flush=True)

    return ftp


def obter_produtos(pagina):
    resposta = sessao.get(
        f"{BASE_API}/produtos",
        params={"page": pagina, "per_page": PER_PAGE},
        timeout=60
    )
    resposta.raise_for_status()

    dados = resposta.json()
    return dados.get("data", []), dados.get("meta", {})


def obter_foto(produto_id):
    resposta = sessao.get(
        f"{BASE_API}/produtos/{produto_id}/fotos",
        timeout=30
    )
    resposta.raise_for_status()

    fotos = resposta.json().get("data", {}).get("geral", [])

    if not fotos:
        return None

    capas = [f for f in fotos if f.get("is_capa") is True]
    foto = capas[0] if capas else fotos[0]

    urls = foto.get("urls") or {}

    return (
        urls.get("full")
        or urls.get("medium")
        or urls.get("thumb")
        or foto.get("url")
    )


def baixar_foto(produto_id, foto_url, arquivo):
    resposta = sessao.get(foto_url, timeout=60)
    resposta.raise_for_status()

    if not resposta.content:
        raise RuntimeError("Imagem vazia.")

    imagem = Image.open(BytesIO(resposta.content))
    imagem.load()

    temporario = str(arquivo) + ".tmp"

    imagem.convert("RGB").save(
        temporario,
        format="PNG"
    )

    if os.path.getsize(temporario) < 1000:
        os.remove(temporario)
        raise RuntimeError("Imagem muito pequena.")

    os.replace(temporario, arquivo)

    return os.path.getsize(arquivo)


def enviar_ftp(ftp, arquivo, nome):
    with open(arquivo, "rb") as imagem:
        ftp.storbinary(
            f"STOR {nome}",
            imagem
        )


def main():
    print("=" * 60, flush=True)
    print("SINCRONIZAÇÃO DE FOTOS - DBSoftware / cPanel", flush=True)
    print("=" * 60, flush=True)

    ftp = conectar_ftp()

    try:
        primeira, meta = obter_produtos(1)

        total = int(meta.get("total", 0))
        ultima_pagina = int(meta.get("last_page", 1))

        print(f"TOTAL DE PRODUTOS: {total}", flush=True)
        print(f"TOTAL DE PÁGINAS: {ultima_pagina}", flush=True)

        arquivos_remotos = {
            os.path.basename(nome)
            for nome in ftp.nlst()
        }

        processados = 0
        baixadas = 0
        enviadas = 0
        existentes = 0
        sem_foto = 0
        erros = 0

        for pagina in range(1, ultima_pagina + 1):
            print(
                f"\n--- PÁGINA {pagina}/{ultima_pagina} ---",
                flush=True
            )

            produtos = primeira if pagina == 1 else obter_produtos(pagina)[0]

            for produto in produtos:
                if processados >= LIMITE_TESTE:
                    print("LIMITE DE TESTE ATINGIDO.", flush=True)
                    break

                processados += 1
                produto_id = produto.get("id")
                nome = produto.get("nome", "")

                if not produto_id:
                    erros += 1
                    continue

                nome_arquivo = f"{produto_id}.png"
                arquivo = PASTA_FOTOS / nome_arquivo

                try:
                    if nome_arquivo in arquivos_remotos:
                        existentes += 1
                        print(
                            f"[{processados}/{total}] JÁ EXISTE NO CPANEL: {produto_id} - {nome}",
                            flush=True
                        )
                        continue

                                        if not arquivo.exists() or arquivo.stat().st_size < 1000:
                        foto_url = obter_foto(produto_id)

                        if str(produto.get("codigo", "")).strip() == "10952":
                            print(f"TESTE PRODUTO 10952 - ID {produto_id}", flush=True)
                            print(f"URL DA FOTO: {foto_url}", flush=True)

                        if not foto_url:
                            sem_foto += 1
                            print(
                                f"[{processados}/{total}] SEM FOTO: {produto_id} - {nome}",
                                flush=True
                            )
                            continue

                        tamanho = baixar_foto(
                            produto_id,
                            foto_url,
                            arquivo
                        )
                        baixadas += 1

                        print(
                            f"[{processados}/{total}] BAIXADA: {produto_id} - {tamanho} bytes",
                            flush=True
                        )

                    enviar_ftp(ftp, arquivo, nome_arquivo)

                    arquivos_remotos.add(nome_arquivo)
                    enviadas += 1

                    print(
                        f"[{processados}/{total}] ENVIADA AO CPANEL: {produto_id} - {nome}",
                        flush=True
                    )
                    enviar_ftp(ftp, arquivo, nome_arquivo)

                    arquivos_remotos.add(nome_arquivo)
                    enviadas += 1

                    print(
                        f"[{processados}/{total}] ENVIADA AO CPANEL: {produto_id} - {nome}",
                        flush=True
                    )

                except Exception as erro:
                    erros += 1
                    print(
                        f"[{processados}/{total}] ERRO {produto_id}: {erro}",
                        flush=True
                    )

            if processados >= LIMITE_TESTE:
                break

        print("\n" + "=" * 60, flush=True)
        print("FINALIZADO", flush=True)
        print("=" * 60, flush=True)
        print(f"PROCESSADOS : {processados}", flush=True)
        print(f"BAIXADAS    : {baixadas}", flush=True)
        print(f"ENVIADAS FTP: {enviadas}", flush=True)
        print(f"JÁ EXISTIAM : {existentes}", flush=True)
        print(f"SEM FOTO    : {sem_foto}", flush=True)
        print(f"ERROS       : {erros}", flush=True)
        print("=" * 60, flush=True)

    finally:
        ftp.quit()
        sessao.close()


if __name__ == "__main__":
    main()
