from app.schemas import CellResult


def export_value(cell: CellResult) -> str:
    """Retorna o valor CSV pela precedência `human_value ?? parsed_value ?? ""`.

    Função pura: nunca lê nem modifica `cell.raw_value` (INV-01).
    """
    if cell.human_value is not None:
        return str(cell.human_value)
    if cell.parsed_value is not None:
        return str(cell.parsed_value)
    return ""
