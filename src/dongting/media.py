"""HP M148dw IPP medium names, millimetres and duplex capabilities."""

PAPERS = {
    "A4": ("iso_a4_210x297mm", 210, 297),
    "A5": ("iso_a5_148x210mm", 148, 210),
    "A6": ("iso_a6_105x148mm", 105, 148),
    "B5": ("jis_b5_182x257mm", 182, 257),
    "Letter": ("na_letter_8.5x11in", 215.9, 279.4),
    "Legal": ("na_legal_8.5x14in", 215.9, 355.6),
    "B6 JIS": ("jis_b6_128x182mm", 128, 182),
    "B5 ISO": ("iso_b5_176x250mm", 176, 250),
    "16K (195 × 270)": ("prc_16k-195x270_195x270mm", 195, 270),
    "16K (184 × 260)": ("prc_16k-184x260_184x260mm", 184, 260),
    "16K (197 × 273)": ("roc_16k_7.75x10.75in", 196.85, 273.05),
    "Executive": ("na_executive_7.25x10.5in", 184.15, 266.7),
    "Foolscap": ("na_foolscap_8.5x13in", 215.9, 330.2),
    "Oficio": ("na_oficio_8.5x13.4in", 215.9, 340.36),
    "4 × 6 英寸": ("na_index-4x6_4x6in", 101.6, 152.4),
    "5 × 8 英寸": ("na_index-5x8_5x8in", 127, 203.2),
    "100 × 150 mm": ("om_small-photo_100x150mm", 100, 150),
    "明信片": ("jpn_hagaki_100x148mm", 100, 148),
    "双明信片": ("jpn_oufuku_148x200mm", 148, 200),
    "10 号信封": ("na_number-10_4.125x9.5in", 104.77, 241.3),
    "Monarch 信封": ("na_monarch_3.875x7.5in", 98.42, 190.5),
    "C5 信封": ("iso_c5_162x229mm", 162, 229),
    "DL 信封": ("iso_dl_110x220mm", 110, 220),
}
DUPLEX = {"A4", "Letter", "Legal", "Foolscap"}
