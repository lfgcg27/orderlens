"""OrderLens · Una tienda sirve dos páginas por HTTP local. La segunda falla una vez."""

import argparse
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from threading import Thread

from pedidos import conciliar, decodificar_lote, informe, leer_pedidos


EJEMPLO = Path(__file__).parent / "ejemplos" / "pedidos.json"


class CargaIncompleta(Exception):
    """No se dispone de todas las páginas para calcular el total."""


def descargar_lote(consultar, paginas=2, avisar=print):
    """Un único reintento por página ante un fallo temporal. Conserva las anteriores."""
    if type(paginas) is not int or paginas < 1:
        raise CargaIncompleta("Se necesita un número positivo de páginas.")
    filas = []
    for pagina in range(1, paginas + 1):
        for intento in (1, 2):
            try:
                datos = consultar(pagina)
            except (OSError, HTTPException) as error:
                avisar(f"Carga incompleta en página {pagina}: {error}. Sin total final.")
                if intento == 2:
                    raise CargaIncompleta(f"Página {pagina} pendiente.") from error
                avisar(f"Reintentando solo la página {pagina}...")
                continue
            if not isinstance(datos, list):
                raise CargaIncompleta(f"Formato incorrecto en página {pagina}.")
            filas.extend(datos)
            avisar(f"Página {pagina} recibida. {len(filas)} filas acumuladas.")
            break
    return filas


def leer_pagina(puerto, pagina):
    conexion = HTTPConnection("127.0.0.1", puerto, timeout=3)
    try:
        conexion.request("GET", f"/pedidos/{pagina}")
        respuesta = conexion.getresponse()
        if respuesta.status in (429, 500, 502, 503, 504):
            raise OSError(f"HTTP {respuesta.status}")
        if respuesta.status != 200:
            raise CargaIncompleta(f"HTTP {respuesta.status} en página {pagina}.")
        try:
            return decodificar_lote(respuesta.read())
        except ValueError as error:
            raise CargaIncompleta(f"JSON inválido en página {pagina}. {error}") from error
    finally:
        conexion.close()


@contextmanager
def tienda_simulada(fallo_persistente=False):
    filas = leer_pedidos(EJEMPLO)
    paginas = {"/pedidos/1": filas[:3], "/pedidos/2": filas[3:]}
    fallo_pendiente = True

    class Tienda(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal fallo_pendiente
            if self.path not in paginas:
                self.send_error(404)
                return
            if self.path == "/pedidos/2" and (fallo_pendiente or fallo_persistente):
                fallo_pendiente = False
                self.send_error(503)
                return
            cuerpo = json.dumps(paginas[self.path]).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, formato, *args):
            pass  # La demostración muestra sus propios avisos.

    with HTTPServer(("127.0.0.1", 0), Tienda) as servidor:
        hilo = Thread(target=servidor.serve_forever, args=(0.05,), daemon=True)
        hilo.start()
        try:
            yield servidor.server_port
        finally:
            servidor.shutdown()
            hilo.join()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fallo-persistente", action="store_true",
                        help="La página 2 también falla en el segundo intento.")
    args = parser.parse_args(argv)
    try:
        with tienda_simulada(args.fallo_persistente) as puerto:
            filas = descargar_lote(lambda pagina: leer_pagina(puerto, pagina))
    except (CargaIncompleta, OSError, ValueError) as error:
        raise SystemExit(f"Lote incompleto. {error} Sin total final.") from error
    print("\nLote completo")
    print(informe(conciliar(filas)))


if __name__ == "__main__":
    main()
