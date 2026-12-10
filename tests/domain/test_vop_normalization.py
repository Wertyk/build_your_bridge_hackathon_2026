import pytest

from countersign.domain.vop import normalize_name


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("  CÔNG TY TNHH Sao Biển Đỏ  ", "SAO BIEN DO"),
        ("Công ty Cổ phần Đồi Mây", "DOI MAY"),
        ("Công ty TNHH Một Thành Viên Đồi Mây", "DOI MAY"),
        ("Công ty TNHH MTV Đồi Mây", "DOI MAY"),
        ("Công ty TNHH Hai Thành Viên Trở Lên Đồi Mây", "DOI MAY"),
        ("Công ty Trách nhiệm hữu hạn Đồi Mây", "DOI MAY"),
        ("CTY TNHH Đòi Mây", "DOI MAY"),
        ("CTY TNHH MTV Đòi Mây", "DOI MAY"),
        ("Doanh Nghiệp Tư Nhân Đồi Mây", "DOI MAY"),
        ("Đặng thị Ánh Đào JSC", "DANG THI ANH DAO"),
        ("Nguyê\u0303n Đan    Mai", "NGUYEN DAN MAI"),
        ("Ａｎａ　Ｆｉｅｓｔａ LLC", "ANA FIESTA"),
        ("Míla De La Crúz, Inc.", "MILA DELA CRUZ"),
        ("Mila Dela Cruz Corp.", "MILA DELA CRUZ"),
        ("Viễn-Lâm/Mộc Co., Ltd.", "VIEN LAM MOC"),
        ("Viễn Lâm Mộc Company Limited", "VIEN LAM MOC"),
        ("CORP CO DESIGN INC", "CORP CO DESIGN"),
        ("SCORE INCENSE LTD", "SCORE INCENSE"),
        ("MADE LA FUENTE CORPORATION", "MADE LA FUENTE"),
        ("CÔNG TY TNHH CO., LTD.", ""),
        ("— . ,  \u0301", ""),
    ],
)
def test_normalize_name(name, expected):
    assert normalize_name(name) == expected
