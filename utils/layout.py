from shiny import ui


# Tarjeta del sidebar con encabezado (sin encabezado si titulo es None)
def seccion(titulo, *hijos):
    return ui.card(
        ui.tags.h3(titulo) if titulo else None,
        *hijos,
        class_="eh-seccion" if titulo else "eh-seccion eh-sin-titulo",
    )


# Envuelve un input_radio_buttons para que se vea como una rejilla de botones (ver styles.css)
def seccion_contenido(id_ver, titulo, *hijos):
    """Bloque del contenido con título y un ojo (checkbox) que muestra u oculta *hijos (solo CSS, ver styles.css)."""
    return ui.div(
        ui.div(
            ui.div(ui.input_checkbox(id_ver, "", True), class_="eh-ojo", title="Mostrar / ocultar"),
            ui.tags.h2(titulo),
            class_="eh-titulo-seccion",
        ),
        ui.div(*hijos, class_="eh-cuerpo"),
        class_="eh-bloque",
    )


def botones(clase, *radio):
    return ui.div(*radio, class_=f"eh-botones {clase}")
