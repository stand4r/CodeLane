from widgets.ImageViewerWidget import IMAGE_EXTENSIONS


def test_png_extension_is_image_not_hex():
    assert ".png" in IMAGE_EXTENSIONS
    assert ".jpg" in IMAGE_EXTENSIONS