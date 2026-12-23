"""Quartiers prioritaires : les codes commune tels que le jeu les écrit."""
import pytest

from france_opendata.erreurs import ParametreInvalide
from france_opendata.qpv import QpvClient


@pytest.fixture
def client(monkeypatch):
    c = QpvClient()
    c.demandes = []

    class Reponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"total_count": 2, "results": [
                {"code_qp": "QN05974M", "code_insee": ['="59350"']},
                {"code_qp": "QN05978M", "code_insee": ['="59009', "59350", '59410"']}]}

    monkeypatch.setattr(c._session, "get", lambda url, params, **_: c.demandes.append(params) or Reponse())
    return c


def test_par_commune_cherche_le_code_en_mot_entier_et_rend_des_codes_nus(client):
    r = client.by_commune("59350")
    assert client.demandes == [{"where": 'code_insee like "59350"', "limit": 100}]
    assert r["nb_qpv"] == 2 and r["qpv_dans_la_commune"]
    assert [q["code_insee"] for q in r["qpv"]] == [["59350"], ["59009", "59350", "59410"]]


def test_un_code_mal_forme_ne_part_pas(client):
    with pytest.raises(ParametreInvalide):
        client.by_commune("5935%")
    assert client.demandes == []
