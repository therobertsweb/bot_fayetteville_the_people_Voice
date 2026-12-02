"""Decodificar bytes no confiables con límites y producir un JPEG nuevo."""
import io
import resource
import sys
import warnings

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 20_000_000


def main():
    try:
        resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024,) * 2)
    except (OSError, ValueError):
        # macOS does not accept RLIMIT_AS on some versions. The input size,
        # pixel count and CPU limits below still apply to the child process.
        if sys.platform != 'darwin':
            raise
    resource.setrlimit(resource.RLIMIT_CPU, (12, 12))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    warnings.simplefilter('error', Image.DecompressionBombWarning)
    data = sys.stdin.buffer.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        raise ValueError('Tamaño de archivo no admitido')
    formats = {'image/jpeg': 'JPEG', 'image/png': 'PNG', 'image/webp': 'WEBP', 'image/gif': 'GIF'}
    expected = formats[sys.argv[1]]
    with Image.open(io.BytesIO(data), formats=list(formats.values())) as source:
        if source.format != expected:
            raise ValueError('Formato real diferente al declarado')
        if source.width * source.height > MAX_PIXELS or min(source.size) < 1:
            raise ValueError('Resolución no admitida')
        if getattr(source, 'n_frames', 1) != 1:
            raise ValueError('Imagen animada no admitida')
        source.verify()
    with Image.open(io.BytesIO(data), formats=[expected]) as source:
        source.load()
        oriented = ImageOps.exif_transpose(source)
        oriented.thumbnail((4096, 4096))
        # Lienzo nuevo: no copiar EXIF, perfiles ICC, texto, comentarios ni
        # bytes añadidos al archivo original. Conservar solo los píxeles.
        rgba = oriented.convert('RGBA')
        clean = Image.new('RGB', rgba.size, 'white')
        clean.paste(rgba, mask=rgba.getchannel('A'))
        output = io.BytesIO()
        clean.save(output, format='JPEG', quality=85)
        encoded = output.getvalue()
        if len(encoded) > MAX_BYTES:
            raise ValueError('Imagen reconstruida demasiado grande')
        sys.stdout.buffer.write(encoded)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        # No devolver cuerpos, metadatos ni rutas del archivo hostil.
        sys.stderr.write('La imagen no supera la validación y reconstrucción.\n')
        raise SystemExit(1)
