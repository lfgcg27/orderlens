"""Pruebas de negocio y del intercambio HTTP con la tienda local."""

from contextlib import redirect_stdout
from io import StringIO
from itertools import permutations
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

from demo import CargaIncompleta, EJEMPLO, descargar_lote, leer_pagina, main, tienda_simulada
from pedidos import conciliar, decodificar_lote, euros, informe, leer_pedidos


def pedido(codigo, importe):
    return {"id": codigo, "importe_centimos": importe}


class Conciliacion(unittest.TestCase):
    def test_ejemplo_de_la_tienda(self):
        r = conciliar(leer_pedidos(EJEMPLO))
        self.assertEqual(r["filas"], 6)
        self.assertEqual(r["confirmados"], {"A": 2000, "C": 0})
        self.assertEqual(r["total_centimos"], 2000)
        self.assertEqual(r["duplicados"], 1)
        self.assertEqual(set(r["revision"]), {"B", "D"})
        self.assertEqual(r["revision"]["B"]["importes_centimos"], [3500, 3800])
        self.assertEqual(r["filas_sin_id"], [])

    def test_json_redirigido_conserva_identificadores_unicode(self):
        ids = ["Lápiz", "東京"]
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "lote.json"
            ruta.write_text(json.dumps([pedido(k, 100) for k in ids]), encoding="utf-8")
            resultado = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).with_name("pedidos.py")), str(ruta), "--json"],
                env={**os.environ, "PYTHONIOENCODING": "cp1252"},
                capture_output=True, timeout=10,
            )
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertEqual(json.loads(resultado.stdout)["confirmados"], {"Lápiz": 100, "東京": 100})

    def test_lista_vacia(self):
        r = conciliar([])
        self.assertEqual(r["total_centimos"], 0)
        self.assertEqual(r["confirmados"], {})
        self.assertEqual(r["revision"], {})

    def test_rechaza_un_documento_que_no_es_lista(self):
        with self.assertRaises(ValueError):
            conciliar({"pedidos": []})

    def test_dos_importes_en_un_objeto_son_ambiguos(self):
        ruta = Mock()
        ruta.read_text.return_value = (
            '[{"id": "B", "importe_centimos": 3500, "importe_centimos": 3800}]'
        )
        with self.assertRaisesRegex(ValueError, "duplicada"):
            leer_pedidos(ruta)

    def test_json_rechaza_constantes_invalidas(self):
        for valor in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(valor=valor), self.assertRaisesRegex(ValueError, "Constante inválida"):
                decodificar_lote('[{"id":"A","importe_centimos":100,"extra":' + valor + '}]')

    def test_cero_valido_y_suma_exacta_en_centimos(self):
        r = conciliar([pedido("A", 0), pedido("B", 10), pedido("C", 20)])
        self.assertEqual(len(r["confirmados"]), 3)
        self.assertEqual(euros(r["total_centimos"]), "0,30 €")

    def test_importes_invalidos_incluido_booleano(self):
        for valor in (None, -1, 2.5, "12", True, False):
            with self.subTest(valor=valor):
                r = conciliar([pedido("A", valor)])
                self.assertIn("A", r["revision"])
                self.assertEqual(r["confirmados"], {})

    def test_filas_sin_id_se_localizan_por_posicion(self):
        r = conciliar([{}, pedido(" ", 3), None, pedido(1, 3), pedido("A", 1)])
        self.assertEqual(r["filas_sin_id"], [1, 2, 3, 4])
        self.assertEqual(r["confirmados"], {"A": 1})
        self.assertIn("[1, 2, 3, 4]", informe(r))

    def test_espacios_exteriores_y_mayusculas(self):
        r = conciliar([pedido(" A ", 5), pedido("A", 5), pedido("a", 9)])
        self.assertEqual(r["duplicados"], 1)
        self.assertEqual(r["total_centimos"], 14)

    def test_un_importe_ausente_bloquea_todo_el_id(self):
        r = conciliar([pedido("A", 20), {"id": "A"}])
        self.assertEqual(r["total_centimos"], 0)
        self.assertIn("A", r["revision"])

    def test_conflicto_con_repeticion_no_se_resuelve_por_mayoria(self):
        r = conciliar([pedido("A", 90), pedido("A", 70), pedido("A", 90)])
        self.assertEqual(r["total_centimos"], 0)
        self.assertEqual(r["duplicados"], 1)
        self.assertIn("A", r["revision"])

    def test_el_orden_de_las_seis_filas_no_afecta_al_resultado(self):
        filas = [pedido("A", 2000), pedido("B", 3500), pedido("C", 0),
                 pedido("A", 2000), pedido("B", 3800), {"id": "D"}]
        referencia = conciliar(filas)
        for orden in permutations(filas):
            self.assertEqual(conciliar(list(orden)), referencia)

    def test_repetir_un_lote_no_acumula_estado(self):
        filas = leer_pedidos(EJEMPLO)
        self.assertEqual(conciliar(filas), conciliar(filas))
        self.assertEqual(conciliar(filas * 2)["total_centimos"], 2000)


class Integracion(unittest.TestCase):
    def test_cero_paginas_no_es_un_lote_vacio(self):
        consultar = Mock()
        for paginas in (0, -1, True):
            with self.subTest(paginas=paginas), self.assertRaises(CargaIncompleta):
                descargar_lote(consultar, paginas=paginas)
        consultar.assert_not_called()

    def test_http_rechaza_id_ambiguo(self):
        with patch("demo.HTTPConnection") as conexion:
            respuesta = conexion.return_value.getresponse.return_value
            respuesta.status = 200
            respuesta.read.return_value = b'[{"id": "A", "id": "B", "importe_centimos": 5}]'
            with self.assertRaisesRegex(CargaIncompleta, "duplicada"):
                leer_pagina(1234, 1)
            conexion.return_value.close.assert_called_once()

    def test_demo_con_fallo_persistente_se_detiene_sin_informe(self):
        salida = StringIO()
        with redirect_stdout(salida), self.assertRaisesRegex(SystemExit, "Página 2 pendiente"):
            main(["--fallo-persistente"])
        self.assertEqual(salida.getvalue().count("HTTP 503"), 2)
        self.assertNotIn("Pedidos confirmados", salida.getvalue())
        self.assertNotIn("Lote completo", salida.getvalue())

    def test_http_404_no_se_reintenta(self):
        with patch("demo.HTTPConnection") as conexion:
            conexion.return_value.getresponse.return_value.status = 404
            with self.assertRaisesRegex(CargaIncompleta, "HTTP 404"):
                descargar_lote(lambda n: leer_pagina(1234, n), avisar=Mock())
            conexion.assert_called_once()

    def test_http_rechaza_json_con_constante_sin_reintentar(self):
        with patch("demo.HTTPConnection") as conexion:
            respuesta = conexion.return_value.getresponse.return_value
            respuesta.status = 200
            respuesta.read.return_value = b'[{"id":"A","importe_centimos":100,"extra":NaN}]'
            with self.assertRaisesRegex(CargaIncompleta, "Constante inválida"):
                descargar_lote(lambda n: leer_pagina(1234, n), avisar=Mock())
            conexion.assert_called_once()

    def test_http_local_recupera_solo_la_segunda_pagina(self):
        with tienda_simulada() as puerto:
            consultar = Mock(side_effect=lambda n: leer_pagina(puerto, n))
            avisos = []
            filas = descargar_lote(consultar, avisar=avisos.append)
        self.assertEqual(consultar.call_args_list, [call(1), call(2), call(2)])
        self.assertTrue(any("503" in aviso for aviso in avisos))
        self.assertEqual(filas, leer_pedidos(EJEMPLO))
        self.assertEqual(conciliar(filas)["total_centimos"], 2000)

    def test_fallo_persistente_no_devuelve_resultado_parcial(self):
        consultar = Mock(side_effect=[[pedido("A", 100)], TimeoutError(), TimeoutError()])
        with self.assertRaisesRegex(CargaIncompleta, "Página 2"):
            descargar_lote(consultar, avisar=Mock())
        self.assertEqual(consultar.call_args_list, [call(1), call(2), call(2)])

    def test_pagina_invalida_no_se_confunde_con_pagina_vacia(self):
        consultar = Mock(return_value={})
        with self.assertRaises(CargaIncompleta):
            descargar_lote(consultar, avisar=Mock())
        consultar.assert_called_once_with(1)
        self.assertEqual(descargar_lote(lambda n: [], avisar=Mock()), [])


if __name__ == "__main__":
    unittest.main()
