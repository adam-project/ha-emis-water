# eMIS – spotřeba vody pro Home Assistant

Vlastní integrace, která čte hodinovou spotřebu vody ze zákaznického portálu
SUEZ eMIS (smart vodoměry). Psaná a nastavená pro portál
[VHS Benešov](https://cz-sitr.suezsmartsolutions.com/eMIS.SE_VHS-Benesov/);
adresu portálu lze při nastavení změnit.

> **Stav: první verze, zatím neověřená v provozu.**

## Co dělá

- Přihlásí se na portál vaším účtem (portál nemá API, čte se HTML stránka
  „Křivka spotřeby").
- Hodinovou spotřebu zapisuje do dlouhodobých statistik
  (`emis_water:consumption_<účet>`, litry) – použitelné v panelu Energie jako voda.
- K tomu zapisuje hodinovou cenu (`emis_water:cost_<účet>`, CZK; jen složka za m³).
- Senzory: poslední data, spotřeba a cena za poslední celý den, tento měsíc
  a minulý měsíc, aktuální cena vody.

Portál zveřejňuje data se zpožděním přes den, proto integrace nemá senzor „dnes".
Data se stahují každé 3 hodiny, poslední 3 dny se přepisují kvůli dodatečným opravám.

## Instalace

1. Marketplace (HACS) → vlastní repozitáře → přidat
   `https://github.com/adam-project/ha-emis-water` jako integraci.
2. Nainstalovat „eMIS – spotřeba vody" a restartovat Home Assistant.
3. Nastavení → Zařízení a služby → Přidat integraci → „eMIS – spotřeba vody",
   zadat jméno a heslo k portálu.

## Ceny

V možnostech integrace: vodné a stočné (Kč/m³), pevné složky (Kč/den) a DPH.
Zadávají se bez DPH tak, jak jsou na faktuře. Výchozí hodnoty odpovídají ceníku
VHS Benešov pro konec roku 2026. Při změně cen se přepočítají jen poslední 3 dny
hodinové statistiky; senzory počítají vždy aktuální cenou.
