from shiny import ui
import enerhabitat as eh
import os
import base64
from pathlib import Path
from datetime import date

from utils.layout import seccion, botones

MAX_CAPAS = 10  # Número máximo de capas por sistema constructivo
MAX_SC = 6 # Número máximo de sistemas constructivos

PRECARGADOS_DIR = "./data/epw/"
IMG_DIR = "./data/img/"

meses = {
    "01": "Enero",
    "02": "Febrero",
    "03": "Marzo",
    "04": "Abril",
    "05": "Mayo",
    "06": "Junio",
    "07": "Julio",
    "08": "Agosto",
    "09": "Septiembre",
    "10": "Octubre",
    "11": "Noviembre",
    "12": "Diciembre",
}

meses_abrev = {k: v[:3] for k, v in meses.items()}

tilt = {"90": "Muro", "0": "Techo"}

azimuth = {
    "0": "Norte",
    "45": "Noreste",
    "90": "Este",
    "135": "Sureste",
    "180": "Sur",
    "225": "Suroeste",
    "270": "Oeste",
    "315": "Noroeste",
}

# Orden de la brújula (rejilla 3x3 con el centro vacío, ver styles.css)
azimuth_brujula = {"315": "NO", "0": "N", "45": "NE", "270": "O", "90": "E", "225": "SO", "180": "S", "135": "SE"}

materiales = eh.config.materials_list()

def build_img_uri(img_file_name):
    img_path = Path(IMG_DIR + f"{img_file_name}")
    encoded = base64.b64encode(img_path.read_bytes()).decode("utf-8")
    return f"data:image/png;base64,{encoded}"

def nuevo_sistema():
    """
    Un sistema constructivo con valores por defecto: una capa activa y MAX_CAPAS capas disponibles.
    """
    return {
        "absortancia": 0.8,
        "capas_activas": 1,
        "capas": {
            capa_id: {"material": materiales[1], "ancho": 0.1}
            for capa_id in range(1, MAX_CAPAS + 1)
        },
    }


def init_sistemas():
    """
    Inicializa un diccionario para almacenar los sistemas constructivos y sus capas.
    """
    return {sc_id: nuevo_sistema() for sc_id in range(1, MAX_SC + 1)}

def side_card():
    return [
        seccion(
            "Datos climáticos",
            ui.input_select(
                id="selector_archivo",
                label="Ubicación (archivo EPW):",
                choices={
                    **{
                        f"precargado_{archivo}": archivo
                        for i, archivo in enumerate(os.listdir(PRECARGADOS_DIR), 1)
                        if os.path.isfile(os.path.join(PRECARGADOS_DIR, archivo))
                    },
                    **{"upload": " 🗎 Subir archivo"},
                },
                selected=f"precargado_{os.listdir(PRECARGADOS_DIR)[0]}",
            ),
            ui.output_ui("ui_upload"),
            botones("eh-mes", ui.input_radio_buttons("mes", "Mes:", meses_abrev, selected=f"{date.today().month:02d}")),
        ),
        seccion(
            "Datos geométricos",
            botones("eh-segmentado", ui.input_radio_buttons("tilt", "", tilt)),
            ui.panel_conditional(
                "input.tilt == '90'",
                ui.div("Orientación", class_="eh-subtitulo"),
                ui.div(
                    botones(
                        "eh-brujula",
                        ui.input_radio_buttons("azimuth", "", azimuth_brujula, selected="180"),
                    ),
                    ui.output_ui("ui_orientacion"),
                    class_="eh-orientacion",
                ),
            ),
        ),
        seccion(
            ui.div("Sistemas constructivos", ui.output_text("contador_sc", inline=True), class_="eh-encabezado"),
            ui.output_ui("ui_sistemas"),
            ui.input_action_button("agregar_sc", "+ Agregar sistema", class_="btn-sm btn-outline-secondary w-100"),
        ),
        seccion(
            None,
            botones(
                "eh-segmentado",
                ui.input_radio_buttons(
                    "aire_acondicionado", label="", choices={0: "Sin AC", 1: "Con AC"}, width="100%"
                ),
            ),
            ui.input_switch("mostrar_Tsa", "Mostrar temperatura sol-aire (Tsa)", False, width="100%"),
            ui.input_task_button(
                "resolver_sc",
                "Calcular",
                label_busy="Calculando...",
                width="100%",
                type="success",
            ),
        ),
    ]


def sc_paneles(num_sc, sistemas):
    """
    Crea los paneles del acordeón de sistemas constructivos (uno por sistema).
    """
    paneles = []

    for sc_id in range(1, num_sc + 1):
        # Obtener las capas activas y sus propiedades
        capas_activas = sistemas[sc_id]["capas_activas"]
        capas = sistemas[sc_id]["capas"]

        # Crear elementos del panel del sistema constructivo
        elementos = [
            # Se coloca sobre el encabezado del panel con CSS (ver .eh-trash)
            ui.input_action_button(
                f"quitar_sc_{sc_id}", ui.span(class_="eh-icono"), class_="eh-trash", title="Eliminar sistema"
            )
            if num_sc > 1
            else None,
            ui.div(
                ui.input_numeric(
                    f"absortancia_{sc_id}",
                    "Absortancia:",
                    value=sistemas[sc_id]["absortancia"],
                    min=0,
                    max=1,
                    step=0.01,
                ),
                class_="eh-absortancia",
            ),
            ui.div("Capa (exterior → interior)", class_="eh-capa-etiqueta"),
            *capa_paneles(sc_id, capas_activas, capas),
            ui.div(
                ui.input_action_button(
                    f"agregar_capa_{sc_id}", "+ Agregar capa", class_="btn-sm btn-outline-primary",
                    disabled=capas_activas >= MAX_CAPAS or None,
                ),
                class_="eh-acciones-capas",
            ),
        ]

        espesor = sum(capas[i]["ancho"] or 0 for i in range(1, capas_activas + 1))
        titulo = ui.span(
            ui.span(class_=f"eh-punto eh-punto-{sc_id}"),
            f"Sistema {sc_id}",
            ui.span(
                f" · {capas_activas} {'capa' if capas_activas == 1 else 'capas'} · {round(espesor, 3):g} m",
                class_="eh-sc-capas",
            ),
        )
        paneles.append(ui.accordion_panel(titulo, *elementos, value=f"SC {sc_id}"))

    return paneles


def capa_paneles(sc_id, capas_activas, capas):
    """
    Crea una fila (material + espesor) por cada capa activa de un sistema constructivo.
    """
    filas = []
    for capa_id in range(1, capas_activas + 1):
        # Asegurarse de que la capa existe en el diccionario de capas
        if capa_id not in capas:
            continue

        filas.append(
            ui.div(
                ui.input_select(
                    f"material_capa_{sc_id}_{capa_id}", "", materiales, selected=capas[capa_id]["material"]
                ),
                ui.input_numeric(
                    f"ancho_capa_{sc_id}_{capa_id}",
                    "",
                    value=capas[capa_id]["ancho"],
                    step=0.01,
                    min=0.01,
                ),
                # Con una sola capa no se puede eliminar: el botón se ve pero desactivado
                ui.input_action_button(
                    f"quitar_capa_{sc_id}_{capa_id}", ui.span(class_="eh-icono"), class_="eh-trash-capa", title="Eliminar capa",
                    disabled=capas_activas <= 1 or None,
                ),
                class_="eh-capa",
            )
        )

    return filas
