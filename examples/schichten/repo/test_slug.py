from slug import slugify

assert slugify("Hallo Welt") == "hallo-welt"
assert slugify("Über uns") == "ueber-uns"
assert slugify("Fragen & Antworten") == "fragen-und-antworten"
