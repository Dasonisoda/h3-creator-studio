"""ジョブの種類ごとのハンドラ。kind(例: h3image.t2i)から Handler を引く。"""
from .. import edition
from . import ace, edit, h3, h3image, mv, sdcpp, short, upscale


def image_handlers() -> dict:
    """画像の仕事(h3image.t2i / h3image.edit)を送る先。版と [edition] image で決める(docs/LITE.md)。"""
    return sdcpp.HANDLERS if edition.engine("image") == "sdcpp" else h3image.HANDLERS


HANDLERS = {**image_handlers(), **h3.HANDLERS, **ace.HANDLERS, **mv.HANDLERS, **short.HANDLERS, **edit.HANDLERS, **upscale.HANDLERS}
