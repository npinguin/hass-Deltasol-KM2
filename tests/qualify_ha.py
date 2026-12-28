"""Real HA lifecycle test with an independent loopback VBus protocol peer.

The peer models all ten local and registered EM relay capabilities.
It is an independent protocol test, not physical RESOL evidence.
"""

import ast
import asyncio
import base64
import cProfile
import faulthandler
import gzip
import io
import json
import logging
import pstats
import select
import shutil
import socketserver
import struct
import sys
import threading
import time
import traceback
from collections import Counter
from contextlib import ExitStack, nullcontext
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise
from pathlib import Path
from types import MappingProxyType
from typing import ClassVar
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ADDRESS = 0x7112
RELAY = 2019
CHANGESET = 0x2734DABC
SENSOR_UID = "00_0010_7112_0100__000_2_0"
SELECT_UID = "isolated-gateway_7112_R4_mode"
MAIN_R1_UID = "isolated-gateway_7112_R1_mode"
EM_UID = "isolated-gateway_7112_M1_R1_mode"
EM_RELAY = 2173
EM_SENSOR_UID = "00_7112_6651_0100__000_4_0"
HQM_SENSOR_UID = "00_0010_7131_0100__004_4_0"
GENERIC_GATEWAYS = {18082: "KM2", 18083: "DL2Plus", 18084: "DL2", 18085: "DL3"}
GENERIC_SENSOR_UID = "00_0010_7FFE_0100__000_2_0"

# Independent wire fixtures: exact 2.08 reference positions, not imported
# production Setting objects. Persistent state belongs to the protocol peer.
CONFIG_SELECTORS = {
    "Heizung_Heizkreis1_OSchaltuhr": (13703, 0),
    "Heizung_Heizkreis1_Aktiviert_SensorSchalter_Nr": (13691, 4),
    "Ausgang_Regler_A1_AktorFunktion": (2602, 7),
    "Ausgang_Regler_A1_Handbetrieb": (2612, 2),
    "Ausgang_Regler_A1_ODrehzahl": (2606, 0),
    "Heizung_Wf2_SolarAus_SpeicherMaske": (11434, 1),
    "Heizung_Heizkreis1_Nachheizung_SolarAus_SpeicherMaske": (14142, 1),
    "Solar_Wf8_Type": (5249, 6),
    "Solar_Wf8_Aktiviert_Modus": (5255, 1),
    "Solar_Wf8_Relais1_Nr": (5276, 1),
    "Solar_Wf8_NhUnterdrueckung_SpeicherMaske": (5301, 1),
    "Anlage_Wf8_Type": (8316, 3),
    "Anlage_Wf8_Aktiviert_Modus": (8323, 1),
    "Anlage_Wf8_Relais1_Nr": (8349, 1),
    "Anlage_Wf8_Sensor1_Nr": (8333, 2),
    "Anlage_Wf8_Sensor2_Nr": (8337, 3),
    "Heizung_Wf3_BwVorerwaermung_OVentil": (11690, 0),
    "Heizung_Wf3_Relais1_Nr": (11623, 4),
    "Heizung_Wf3_SensorDurchfluss1_Nr": (11617, 4),
    "Heizung_Wf3_Sensor3_Nr": (11600, 3),
    "Heizung_Wf3_Sensor2_Nr": (11596, 2),
    "Heizung_Wf3_Sensor1_Nr": (11592, 1),
    "Heizung_Wf3_Aktiviert_Modus": (11575, 1),
    "Heizung_Wf3_Type": (11568, 3),
    "Anlage_Wf2_Relais1_Nr": (6843, 2),
    "Anlage_Wf2_Sensor3_Nr": (6835, 3),
    "Anlage_Wf2_Sensor2_Nr": (6831, 2),
    "Anlage_Wf2_Sensor1_Nr": (6827, 1),
    "Anlage_Wf5_Sensor4_Nr": (7592, 22),
    "Anlage_Wf5_Sensor3_Nr": (7588, 1),
    "Anlage_Wf5_Sensor2_Nr": (7584, 2),
    "Anlage_Wf5_Sensor1_Nr": (7580, 22),
    "Anlage_Wf7_Type": (8065, 8),
    "Anlage_Wf7_Aktiviert_Modus": (8072, 1),
    "Anlage_Wf7_Relais1_Nr": (8098, 2),
    "Anlage_Wf7_Sensor1_Nr": (8082, 1),
    "Anlage_Wf7_Sensor2_Nr": (8086, 2),
    "Anlage_Wf7_Sensor3_Nr": (8090, 3),
    "Heizung_Heizkreis1_Energiesparbetrieb_Sensor1_Nr": (14160, 5),
    "Heizung_Wf2_Type": (11417, 2),
    "Heizung_Wf2_Aktiviert_Modus": (11424, 1),
    "Heizung_Wf2_ThBwErwaermung_OLadepumpe": (11526, 1),
    "Heizung_Wf2_Relais2_Nr": (11480, 2),
    "Heizung_Wf2_NhRelais1_Nr": (11488, 3),
    "Heizung_Wf2_Sensor1_Nr": (11441, 4),
    "Heizung_Wf2_Sensor2_Nr": (11445, 5),
    "Heizung_Wf2_SensorBetriebsartenschalter1_Nr": (11458, 6),
    "Heizung_Wf2_SensorSchalter1_Nr": (11462, 7),
    "Solar_Funktionskontrolle_Unterbrechung_Basis_MeldungVorhanden": (6384, 0),
    "Solar_Funktionskontrolle_Unterbrechung_Basis_NeueMeldungVorhanden": (6387, 0),
    "Solar_Funktionskontrolle_Kurzschluss_Basis_MeldungVorhanden": (6395, 1),
    "Solar_Funktionskontrolle_Kurzschluss_Basis_NeueMeldungVorhanden": (6398, 0),
    "Solar_Funktionskontrolle_dTZuHoch_Basis_MeldungVorhanden": (6406, 1),
    "Solar_Funktionskontrolle_dTZuHoch_Basis_NeueMeldungVorhanden": (6409, 1),
    "Solar_Funktionskontrolle_Nachtzirkulation_Basis_MeldungVorhanden": (6416, 0),
    "Solar_Funktionskontrolle_Nachtzirkulation_Basis_NeueMeldungVorhanden": (6419, 0),
    "Solar_Funktionskontrolle_VlRlVertauscht_Basis_MeldungVorhanden": (6425, 1),
    "Solar_Funktionskontrolle_VlRlVertauscht_Basis_NeueMeldungVorhanden": (6428, 0),
    "Solar_Funktionskontrolle_Ueberdruck_Basis_MeldungVorhanden": (6435, 1),
    "Solar_Funktionskontrolle_Ueberdruck_Basis_NeueMeldungVorhanden": (6438, 1),
    "Solar_Funktionskontrolle_Minderdruck_Basis_MeldungVorhanden": (6445, 0),
    "Solar_Funktionskontrolle_Minderdruck_Basis_NeueMeldungVorhanden": (6448, 0),
    "Solar_Funktionskontrolle_Neustarts_Basis_MeldungVorhanden": (6455, 1),
    "Solar_Funktionskontrolle_Neustarts_Basis_NeueMeldungVorhanden": (6458, 0),
    "Solar_Funktionskontrolle_SpeicherMaximal_Basis_MeldungVorhanden": (6466, 1),
    "Solar_Funktionskontrolle_SpeicherMaximal_Basis_NeueMeldungVorhanden": (6469, 1),
    "Solar_Funktionskontrolle_Datenspeicher_Basis_MeldungVorhanden": (6482, 0),
    "Solar_Funktionskontrolle_Datenspeicher_Basis_NeueMeldungVorhanden": (6485, 0),
    "Solar_Funktionskontrolle_Echtzeituhr_Basis_MeldungVorhanden": (6492, 1),
    "Solar_Funktionskontrolle_Echtzeituhr_Basis_NeueMeldungVorhanden": (6495, 0),
    "Solar_Funktionskontrolle_Volumenstromueberwachung_Basis_MeldungVorhanden": (
        6501,
        1,
    ),
    "Solar_Funktionskontrolle_Volumenstromueberwachung_Basis_NeueMeldungVorhanden": (
        6504,
        1,
    ),
    "SDKarte_Status_KeineKarte": (18226, 0),
    "SDKarte_Status_KarteVorhanden": (18227, 1),
    "SDKarte_Status_Restzeit": (18233, 12),
    "SDKarte_Status_Schreibfehler": (18228, 0),
    "SDKarte_Status_KarteUnbekannt": (18229, 0),
    "SDKarte_Status_KarteUnformatiert": (18230, 0),
    "SDKarte_Status_KarteVoll": (18231, 0),
    "SDKarte_Status_KarteSchreibgeschuetzt": (18232, 0),
    "Anlage_Wf1_Sensor1_Nr": (6576, 1),
    "Anlage_Wf1_Relais1_Nr": (6592, 2),
    "Anlage_Wf1_Relais2_Nr": (6600, 3),
    "Heizung_Heizkreis1_Kuehlung_ExtSchalter_Sensor1_Nr": (14068, 8),
    "Heizung_Heizkreis1_Kuehlung_Kuehlsystem": (14075, 0),
    "Anlage_Wf1_Type": (6559, 2),
    "Anlage_Wf1_Aktiviert_SensorSchalter_Nr": (6568, 4),
    "Anlage_Wf2_Type": (6810, 6),
    "Anlage_Wf2_Nr": (6811, 1),
    "Anlage_Wf2_Status": (6812, 10),
    "Anlage_Wf2_Aktiviert_SensorSchalter_Nr": (6819, 0),
    "Heizung_Wf2_FeststoffkesselMaske": (11437, 1),
    "Heizung_Heizkreis1_Nachheizung_FeststoffkesselMaske": (14038, 1),
    "Anlage_Wf10_Type": (8818, 0),
    "Anlage_Wf11_Type": (9069, 0),
    "Anlage_Wf12_Type": (9320, 0),
    "Anlage_Wf13_Type": (9571, 0),
    "Anlage_Wf14_Type": (9822, 0),
    "Anlage_Wf15_Type": (10073, 0),
    "Anlage_Wf16_Type": (10324, 0),
    "Anlage_Wf2_Feststoffkessel_OMischer": (6936, 0),
    "Anlage_Wf3_Type": (7061, 11),
    "Anlage_Wf3_Aktiviert_Modus": (7068, 1),
    "Anlage_Wf3_Sensor1_Nr": (7078, 1),
    "Anlage_Wf3_Sensor2_Nr": (7082, 2),
    "Anlage_Wf3_Sensor3_Nr": (7086, 3),
    "Anlage_Wf3_Relais1_Nr": (7094, 1),
    "Anlage_Wf3_Relais2_Nr": (7102, 2),
    "Heizung_Heizkreis1_Type": (13684, 1),
    "Heizung_Heizkreis1_Nr": (13685, 1),
    "Heizung_Heizkreis1_Betriebsstatus": (13687, 8),
    "Heizung_Heizkreis1_TVorlaufSoll_C": (13812, 425),
    "Heizung_Heizkreis1_TVorlaufSoll_F": (13813, 1085),
    "Heizung_Heizkreis1_Heizsystem": (13978, 1),
    "Heizung_Heizkreis1_Sensor1_Nr": (13796, 1),
    "Heizung_Heizkreis1_Relais1_Nr": (13764, 1),
    "Heizung_Heizkreis1_Relais2_Nr": (13772, 2),
    "Heizung_Heizkreis1_Relais3_Nr": (13780, 3),
    "Heizung_RelaisAnforderung1_Type": (10724, 1),
    "Heizung_RelaisAnforderung1_OAusgang1": (10744, 1),
    "Heizung_RelaisAnforderung1_Ausgang1_Nr": (10745, 1),
    "Heizung_RelaisAnforderung1_Ausgang_OVorlauf": (10773, 1),
    "Heizung_RelaisAnforderung1_Ausgang_Vorlauf_Sensor1_Nr": (10775, 2),
    "Heizung_RelaisAnforderung1_Aktiviert_Modus": (10727, 1),
    "Heizung_RelaisAnforderung1_ORelais1": (10734, 1),
    "Heizung_RelaisAnforderung1_Relais1_Nr": (10735, 2),
    "Anlage_Wf6_Type": (7814, 5),
    "Anlage_Wf6_Aktiviert_Modus": (7821, 1),
    "Anlage_Wf6_Sensor1_Nr": (7831, 1),
    "Anlage_Wf6_Sensor2_Nr": (7835, 2),
    "Anlage_Wf6_Relais1_Nr": (7847, 4),
    "Anlage_Wf5_Type": (7563, 9),
    "Anlage_Wf5_Aktiviert_SensorSchalter_Nr": (7572, 4),
    "Anlage_Wf5_OSchaltuhr": (7578, 0),
    "Anlage_Wf5_Funktionsblock_OVolumenstrom": (7751, 0),
    "Anlage_Wf5_Relais1_Nr": (7596, 4),
    "Anlage_Wf5_Relais1_Funktion": (7597, 1308),
    "Aktor4_Funktion": (2675, 1308),
    "Aktor4_RelaisNr": (2676, 3),
    "Aktor4_AusgangNr": (2677, 0),
    "Relais_Regler_R3_AktorFunktion": (1999, 1308),
    "Relais_Regler_R1_AktorFunktion": (1971, 2),
    "Anlage_Wf5_Funktionsblock_Bezugsrelais1_Nr": (7741, 257),
    "Anlage_Wf5_Funktionsblock_Bezugsrelais2_Nr": (7742, 0),
    "Anlage_Wf5_Funktionsblock_Bezugsrelais3_Nr": (7743, 0),
    "Anlage_Wf5_Funktionsblock_Bezugsrelais4_Nr": (7744, 0),
    "Anlage_Wf5_Funktionsblock_Bezugsrelais5_Nr": (7745, 0),
    "Anlage_Wf9_Type": (8567, 1),
    "Anlage_Wf9_Aktiviert_SensorSchalter_Nr": (8576, 4),
    "Anlage_Wf9_Relais1_Nr": (8600, 71),
    "Anlage_Wf9_Relais1_Funktion": (8601, 2323),
    "Anlage_Wf9_Bezugsrelais1_Nr": (8624, 257),
    "Aktor71_Funktion": (3010, 2323),
    "Aktor71_RelaisNr": (3011, 2),
    "Aktor71_AusgangNr": (3012, 0),
    "Relais_Regler_R2_AktorFunktion": (1985, 2323),
    "Anlage_Wf9_Parallelrelais_dtNachlauf": (8630, 10),
    "Anlage_Wf9_Parallelrelais_dtVerzoegerung": (8632, 10),
    "Heizung_Heizkreis1_System": (13697, 2),
    "Heizung_Heizkreis1_ONachheizung": (13705, 1),
    "Heizung_Heizkreis1_OFernzugriff": (14044, 1),
    "Heizung_Heizkreis1_Fernzugriff_Modus": (14045, 2),
    "Heizung_Heizkreis1_Nachheizung_Aktiviert_Modus": (13708, 1),
    "Heizung_Heizkreis1_Sensor4_Nr": (13804, 4),
    "Heizung_Heizkreis1_Sensor5_Nr": (13808, 5),
    "Heizung_Heizkreis1_Relais6_Nr": (14003, 2),
    "Heizung_Heizkreis1_Kuehlung_Relais1_Nr": (14059, 3),
    "Anlage_WTUmwaelzpumpe_Aktiviert_Modus": (10607, 1),
    "Anlage_WTUmwaelzpumpe_Relais_Nr": (10614, 2),
    "Heizung_RelaisPumpe1_Type": (11166, 2),
    "Heizung_RelaisPumpe1_Aktiviert_Modus": (11169, 1),
    "Heizung_RelaisPumpe1_Relais1_Nr": (11171, 4),
    "Heizung_RelaisPumpe1_AnlaufNachlauf_Sensor1_Nr": (11189, 6),
    "Heizung_Heizkreis1_Sensor2_Nr": (13800, 3),
    "Heizung_Heizkreis1_Raumthermostat1_Option": (13819, 1),
    "Heizung_Heizkreis1_Raumthermostat1_OSchaltuhr": (13821, 1),
    "Heizung_Heizkreis1_Raumthermostat1_Typ": (13823, 0),
    "Heizung_Heizkreis1_Raumthermostat1_Sensor1_Nr": (13834, 4),
    # Explicitly model every alternative: an absent slot is not a failed lookup.
    "Heizung_Heizkreis1_Raumthermostat2_Option": (13851, 0),
    "Heizung_Heizkreis1_Raumthermostat2_Aktiviert": (13852, 1),
    "Heizung_Heizkreis1_Raumthermostat2_Typ": (13855, 0),
    "Heizung_Heizkreis1_Raumthermostat2_Sensor1_Nr": (13866, 5),
    "Heizung_Heizkreis1_Raumthermostat3_Option": (13883, 0),
    "Heizung_Heizkreis1_Raumthermostat4_Option": (13915, 0),
    "Heizung_Heizkreis1_Raumthermostat5_Option": (13947, 0),
    "Heizung_Heizkreis2_Type": (14179, 1),
    "Heizung_Heizkreis2_Kopplung": (14534, 1),
    "InbetriebnahmeAbgeschlossen": (68, 1),
    "Wmz1_Type": (17260, 1),
    "Wmz1_Aktiviert_Modus": (17263, 1),
    # A configured measured HQM, not just an activity value. These exact
    # native prerequisites belong to the controller-owned activity contract.
    "Wmz1_OVolumenstromSensor": (17270, 1),
    "Wmz1_Sensor1_Nr": (17359, 1),
    "Wmz1_Sensor2_Nr": (17363, 2),
    "Wmz1_Sensor3_Nr": (17367, 3),
    "Wmz1_OBezugsrelais1": (17371, 0),
    "Relais_Modul1_R1_AktorFunktion": (2167, 2),
    "Solar_SystemId": (3416, 20201),
    "Solar_ParallelbeladungMoeglich": (3439, 1),
    "Solar_Wf1_Roehrenkollektor_KollektorMaske": (3839, 3),
    "Solar_Wf1_Roehrenkollektor_Aktiviert_SensorSchalter_Nr": (3836, 4),
    "Solar_Wf1_Bypass_Aktiviert_SensorSchalter_Nr": (3890, 4),
    "Solar_Wf1_CsBypass_Aktiviert_SensorSchalter_Nr": (3983, 4),
    "Solar_Wf1_Zieltemperatur_Aktiviert_SensorSchalter_Nr": (4337, 4),
    "Solar_Wf1_ExtWT_SpeicherMaske": (4089, 3),
    "Solar_Wf1_ExtWT_Sensor1_Nr": (4094, 4),
    "Solar_Wf1_ExtWT_Sensor2_Nr": (4098, 5),
    "Solar_Wf1_ExtWT_Relais1_Nr": (4102, 3),
    "Solar_Relais1_Nr": (3452, 1),
    "Solar_Relais1_Funktion": (3453, 2),
    "Aktor1_Funktion": (2660, 2),
    "Aktor1_RelaisNr": (2661, 1),
    "Aktor1_AusgangNr": (2662, 0),
    "Solar_Kol1_Sensor1_Nr": (3536, 1),
    "Solar_Sp1_Sensor1_Nr": (3576, 2),
    "Solar_Sp2_Sensor1_Nr": (3612, 3),
    "Solar_Wf1_Bypass_Sensor1_Nr": (3896, 4),
    "Solar_Wf1_Bypass_Relais1_Nr": (3900, 2),
    "Solar_Wf1_Bypass_Variante": (3894, 0),
    "Solar_Wf1_Bypass_KollektorMaske": (3893, 3),
    "Solar_Kol2_Sensor1_Nr": (3550, 5),
    "Solar_Wf1_CsBypass_SensorEinstrahlung_Nr": (3988, 6),
    "Solar_Wf1_CsBypass_KollektorMaske": (3986, 1),
    "Solar_Wf1_Zieltemperatur_Sensor1_Nr": (4341, 7),
    "Heizung_Wf1_Type": (11266, 4),
    "Heizung_Wf1_Zirkulation_Variante": (11405, 0),
    "Heizung_Wf1_Aktiviert_SensorSchalter_Nr": (11275, 4),
    "Heizung_Wf1_Sensor1_Nr": (11290, 1),
    "Heizung_Wf1_SensorSchalter1_Nr": (11311, 3),
    "Heizung_Wf1_Relais1_Nr": (11321, 2),
    "Heizung_Wf1_Zirkulation_dtLaufzeit": (11406, 180),
    "Heizung_Wf1_Zirkulation_dtPausenzeit": (11407, 30),
    "Heizung_Wf1_Zirkulation_dtVerzoegerung": (11414, 0),
}
CONFIG_SETTINGS = {
    "Heizung_Heizkreis2_Aktiviert_Modus": (14184, 1, 0, 2),
    "Heizung_Heizkreis1_Aktiviert_Modus": (13689, 1, 0, 2),
    "Solar_Beladungstyp": (3417, 0, 0, 1),
    "Solar_Losreissimpuls": (3438, 10, 10, 300),
    "Solar_Sp2_Aktiviert_Modus": (3640, 1, 0, 2),
    "Solar_Sp1_Aktiviert_Modus": (3604, 1, 0, 2),
    "Heizung_Wf2_OFeststoffkesselAus": (11436, 0, 0, 1),
    "Heizung_Heizkreis1_Nachheizung_OFeststoffkesselAus": (14037, 0, 0, 1),
    "Anlage_Wf5_Funktionsblock_OBezugsrelais": (7739, 0, 0, 1),
    "Anlage_Wf5_Funktionsblock_Bezugsrelais_Modus": (7740, 0, 0, 3),
    "Anlage_Wf9_Parallelrelais_ONachlauf": (8629, 0, 0, 1),
    "Anlage_Wf9_Parallelrelais_OVerzoegerung": (8631, 0, 0, 1),
    "Solar_Wf1_Zieltemperatur_Aktiviert_Modus": (4335, 1, 0, 2),
    "Solar_Wf1_CsBypass_Aktiviert_Modus": (3981, 1, 0, 2),
    "Solar_Wf1_Bypass_Aktiviert_Modus": (3888, 1, 0, 2),
    "Solar_Wf1_Roehrenkollektor_Aktiviert_Modus": (3834, 1, 0, 2),
    "Anlage_Wf5_Funktionsblock_OMindestausschaltzeit": (7747, 1, 0, 1),
    "Anlage_Wf1_Aktiviert_Modus": (6566, 1, 0, 2),
    "Anlage_Wf2_Aktiviert_Modus": (6817, 1, 0, 2),
    "Anlage_Wf5_Aktiviert_Modus": (7570, 1, 0, 2),
    "Anlage_Wf2_Feststoffkessel_Anstieg": (6929, 20, 10, 200),
    "Anlage_Wf9_Aktiviert_Modus": (8574, 1, 0, 2),
    "Heizung_RelaisAnforderung1_OMindestlaufzeit": (10798, 1, 0, 1),
    "Heizung_Wf1_Aktiviert_Modus": (11273, 1, 0, 2),
    "Heizung_Heizkreis1_Nachheizung_Modus": (13706, 0, 0, 2),
    "Heizung_RelaisPumpe1_Anlauf_Modus": (11178, 2, 0, 2),
    "Heizung_RelaisPumpe1_Nachlauf_Modus": (11183, 1, 0, 2),
    "Heizung_Heizkreis1_Raumthermostat1_Aktiviert": (13820, 1, 0, 2),
    "Heizung_Heizkreis1_RTH_HKaus": (14041, 0, 0, 1),
    "Heizung_Heizkreis1_Raumthermostat1_TRaum": (13824, 200, 100, 300),
    "Heizung_Heizkreis1_Raumthermostat1_dTRaum": (13827, 10, 5, 200),
    "Heizung_RelaisPumpe1_Anlauf_TAnlauf": (11179, 400, 100, 900),
    "Heizung_Wf3_BwVorerwaermung_TMax": (11691, 600, 200, 900),
    "Heizung_Wf3_BwVorerwaermung_dTMax": (11696, 50, 5, 100),
    "Heizung_Wf2_ThBwErwaermung_Modus": (11529, 0, 0, 1),
    "Heizung_Wf2_OBetriebsartenschalterAus": (11438, 0, 0, 1),
    "Heizung_Wf2_ThBwErwaermung_OManuelleAufheizung": (11538, 0, 0, 1),
    "Heizung_Wf2_ThBwErwaermung_TEin": (11530, 400, 0, 940),
    "Heizung_Wf2_ThBwErwaermung_TAus": (11533, 600, 10, 950),
    "Heizung_Heizkreis1_Kuehlung_Modus": (14066, 0, 0, 2),
    "Solar_Kol1_Omin": (3533, 0, 0, 1),
    "Solar_Kol1_Tmin": (3539, 200, 100, 900),
    "Heizung_Heizkreis1_Nachheizung_OFruehstart": (13714, 1, 0, 1),
    "Heizung_Heizkreis1_Nachheizung_OBlockierung": (13716, 1, 0, 1),
    "Heizung_Heizkreis1_Kuehlung_OTimer": (14098, 1, 0, 1),
    "Heizung_Wf2_OUrlaubAus": (11432, 0, 0, 1),
    "Heizung_Wf2_OSolarAus": (11433, 0, 0, 1),
    "Heizung_Wf2_SolarAus_OTSoll": (11435, 0, 0, 1),
    "Heizung_Heizkreis1_Nachheizung_OSolarAus": (14141, 0, 0, 1),
    "Heizung_Heizkreis1_Nachheizung_SolarAus_OTSoll": (14143, 0, 0, 1),
    "Solar_Wf8_NhUnterdrueckung_OSpSoll": (5302, 0, 0, 1),
    "Solar_Sp1_Tsoll": (3588, 500, 40, 950),
    "Solar_Sp1_Tmax": (3591, 800, 40, 950),
    "Anlage_Wf8_OSchaltuhr": (8331, 0, 0, 1),
    "Heizung_Wf3_BwVorerwaermung_dTAus": (11704, 40, 5, 495),
    "Heizung_Wf3_BwVorerwaermung_dTEin": (11701, 60, 10, 500),
    "Heizung_Wf3_BwVorerwaermung_ODifferenz": (11700, 1, 0, 1),
    "Anlage_Wf2_Feststoffkessel_Zieltemperatur_TZiel": (6933, 600, 300, 850),
    "Anlage_Wf2_Feststoffkessel_OZieltemperatur": (6932, 1, 0, 1),
    "Anlage_Wf5_Funktionsblock_Anstieg": (7736, 20, 5, 200),
    "Anlage_Wf5_Funktionsblock_dTSoll": (7717, 100, 20, 1000),
    "Anlage_Wf5_Funktionsblock_dTAus": (7714, 40, 5, 495),
    "Anlage_Wf5_Funktionsblock_dTEin": (7711, 60, 10, 500),
    "Anlage_Wf5_Funktionsblock_TTh2Aus": (7729, 500, -400, 2500),
    "Anlage_Wf5_Funktionsblock_TTh2Ein": (7726, 600, -400, 2500),
    "Anlage_Wf5_Funktionsblock_TTh1Aus": (7723, 500, -400, 2500),
    "Anlage_Wf5_Funktionsblock_TTh1Ein": (7720, 400, -400, 2500),
    "Anlage_Wf5_Funktionsblock_ODifferenz": (7708, 1, 0, 1),
    "Anlage_Wf5_Funktionsblock_OThermostat2": (7710, 1, 0, 1),
    "Anlage_Wf5_Funktionsblock_OThermostat1": (7709, 1, 0, 1),
    "Anlage_Wf7_Ruecklaufanhebung_OSommerAus": (8200, 1, 0, 1),
    "Anlage_Wf7_Ruecklaufanhebung_TSommerAus": (8207, 200, 100, 600),
    "Heizung_Heizkreis1_OEnergiesparbetrieb": (14158, 1, 0, 1),
    "Heizung_Heizkreis1_Energiesparbetrieb_dTAus": (14163, 40, 10, 490),
    "Heizung_Heizkreis1_Energiesparbetrieb_dtPause": (14166, 15, 0, 60),
    "Heizung_Heizkreis1_Energiesparbetrieb_dtLaufzeit": (14167, 2, 0, 60),
    "Anlage_WTUmwaelzpumpe_ORuhemodus": (10650, 1, 0, 1),
    "Anlage_WTUmwaelzpumpe_ONachlauf": (10647, 1, 0, 1),
    "Solar_Wf1_ExtWT_OZieltemperatur": (4091, 1, 0, 1),
    "Heizung_Heizkreis2_OUrlaub": (14671, 0, 0, 1),
    "Heizung_Heizkreis1_OUrlaub": (14176, 0, 0, 1),
    "Heizung_Heizkreis1_Heizgrenze": (13740, 1, 0, 1),
    "Heizung_Heizkreis1_OHeizgrenze": (13739, 1, 0, 1),
    "Heizung_Wf2_ThBwErwaermung_ONachlaufzeit": (11527, 1, 0, 1),
    "Heizung_Wf2_ThBwErwaermung_Nachlaufzeit": (11528, 4, 1, 10),
    "Solar_OSpreizladung": (3424, 1, 0, 1),
    "Solar_OPumpenverzoegerung": (3422, 1, 0, 1),
    "Solar_OPausendrehzahl": (3420, 1, 0, 1),
    "Display_Invertiert": (18260, 0, 0, 1),
    "SDKarte_Logging_Intervall": (18234, 60, 1, 1200),
    "SDKarte_Logging_Methode": (18235, 0, 0, 1),
    "Anlage_Wf1_Mischer_TZiel": (6629, 600, 0, 1300),
    "Heizung_Heizkreis1_Kuehlung_Aussen_TAussen": (14072, 200, 200, 400),
    "Heizung_Heizkreis1_Kuehlung_Kuehlsystem_TVorlauf": (14076, 200, 50, 250),
    "Heizung_Heizkreis1_Kuehlung_Kuehlsystem_TAussen1": (14080, 300, 150, 450),
    "Heizung_Heizkreis1_Kuehlung_Kuehlsystem_TVorlauf1": (14083, 200, 50, 250),
    "Heizung_Heizkreis1_Kuehlung_Kuehlsystem_TAussen2": (14086, 400, 150, 450),
    "Heizung_Heizkreis1_Kuehlung_Kuehlsystem_TVorlauf2": (14089, 100, 50, 250),
    "Anlage_Wf1_Mischer_dtIntervall": (6625, 4, 1, 20),
    "Heizung_Heizkreis1_Heizkurve": (13698, 12, 3, 30),
    "Heizung_Heizkreis1_Heizsystem_Gerade_TAussen1": (13979, 100, -200, 200),
    "Heizung_Heizkreis1_Heizsystem_Gerade_TVorlauf1": (13982, 400, 200, 900),
    "Heizung_Heizkreis1_Heizsystem_Gerade_TAussen2": (13985, -100, -200, 200),
    "Heizung_Heizkreis1_Heizsystem_Gerade_TVorlauf2": (13988, 600, 200, 900),
    "Heizung_Heizkreis1_Heizsystem_Raum_TStart": (13991, 400, 200, 600),
    "Heizung_Heizkreis1_Heizsystem_Raumeinfluss_Faktor": (14174, 4, 1, 9),
    "Heizung_Heizkreis1_Heizsystem_Raumeinfluss_Abweichung": (14175, 2, 1, 3),
    "Heizung_Heizkreis1_MischerIntervall": (13719, 4, 1, 20),
    "Heizung_Heizkreis1_Mischer_dTEin": (14168, 15, 5, 50),
    "Heizung_Heizkreis1_Mischer_dTAus": (14171, 10, 0, 45),
    "Heizung_RelaisAnforderung1_Mindestlaufzeit_tMin": (10799, 10, 0, 120),
    "Heizung_RelaisAnforderung1_Ausgang_dTSollVorlauf": (10770, 50, 0, 200),
    "Heizung_RelaisAnforderung1_Ausgang_Vorlauf_dTHysterese": (10778, 10, 5, 200),
    "Heizung_RelaisAnforderung1_Ausgang_Vorlauf_dVKorrektur": (10781, 1, 0, 10),
    "Heizung_RelaisAnforderung1_Ausgang_Vorlauf_dtIntervall": (10782, 30, 10, 600),
    "Anlage_Wf5_Funktionsblock_dtMindestausschaltzeit": (7748, 60, 1, 1439),
    "Heizung_Heizkreis1_Nachheizung_dTEin": (13747, -50, -150, 445),
    "Heizung_Heizkreis1_Nachheizung_dTAus": (13750, 50, -145, 450),
    "Heizung_Heizkreis1_Nachheizung_tFruehstart": (13715, 60, 0, 300),
    "Heizung_Heizkreis1_Nachheizung_tBlockierung": (13717, 30, 0, 300),
    "Heizung_Heizkreis1_Kuehlung_Timer_tEin": (14099, 540, 0, 1425),
    "Heizung_Heizkreis1_Kuehlung_Timer_tAus": (14100, 1200, 0, 1425),
    "Anlage_WTUmwaelzpumpe_SollDrehzahl": (10646, 40, 20, 100),
    "Anlage_WTUmwaelzpumpe_Nachlaufzeit": (10648, 20, 0, 60),
    "Anlage_WTUmwaelzpumpe_RuhemodusDauer": (10651, 120, 5, 240),
    "Heizung_RelaisPumpe1_Anlauf_dtAnlauf": (11182, 60, 0, 300),
    "Heizung_RelaisPumpe1_Nachlauf_TNachlauf": (11184, 500, 100, 900),
    "Heizung_Heizkreis1_TSommerTag": (13741, 200, 0, 400),
    "Heizung_Heizkreis1_TSommerNacht": (13744, 0, 0, 400),
    "Heizung_Heizkreis1_tSommerTagEin": (13700, 540, 0, 1425),
    "Heizung_Heizkreis1_tSommerTagAus": (13701, 1260, 0, 1425),
    "Heizung_Heizkreis1_Raumthermostat1_dTAbsenkung": (13830, 50, 10, 200),
    "Urlaubsfunktion_Tage": (19063, 0, 0, 200),
    "Heizung_Heizkreis1_Betriebsart": (14014, 0, 0, 5),
    "Heizung_Heizkreis2_Betriebsart": (14509, 0, 0, 5),
    "Wmz1_OAlternativAnzeige": (17273, 0, 0, 1),
    "Wmz1_AlternativAnzeigeEinheit": (17274, 0, 0, 3),
    "Wmz1_AlternativAnzeigeFaktor": (17275, 5000000, 1, 1000000000),
    "Relais_Regler_R1_MinDrehzahl": (1974, 30, 20, 100),
    "Relais_Regler_R1_MaxDrehzahl": (1975, 80, 20, 100),
    "Relais_Modul1_R1_MinDrehzahl": (2170, 30, 20, 100),
    "Relais_Modul1_R1_MaxDrehzahl": (2171, 80, 20, 100),
    "Anlage_Wf2_Feststoffkessel_dTEin": (6914, 50, 20, 300),
    "Anlage_Wf2_Feststoffkessel_dTAus": (6917, 30, 10, 290),
    "Anlage_Wf2_Feststoffkessel_dTSoll": (6920, 100, 30, 400),
    "Anlage_Wf2_Feststoffkessel_TMax": (6923, 800, 40, 950),
    "Anlage_Wf2_Feststoffkessel_TMin": (6926, 600, 40, 950),
    "Anlage_Wf3_RLBeimischung_dTEin": (7261, 50, 10, 250),
    "Anlage_Wf3_RLBeimischung_dTAus": (7264, 30, 5, 240),
    "Anlage_Wf3_RLBeimischung_dTSoll": (7267, 70, -200, 250),
    "Anlage_Wf3_RLBeimischung_Mischerlaufzeit": (7273, 105, 10, 600),
    "Anlage_Wf3_RLBeimischung_Mischerstellzeit": (7274, 2, 1, 20),
    "Solar_Wf1_Roehrenkollektor_tBeginn": (3840, 360, 0, 1410),
    "Solar_Wf1_Roehrenkollektor_tEnde": (3841, 420, 0, 1410),
    "Solar_Wf1_Roehrenkollektor_Laufzeit": (3842, 30, 5, 600),
    "Solar_Wf1_Roehrenkollektor_Pausezeit": (3843, 10, 1, 60),
    "Solar_Wf1_ExtWT_Nachlaufzeit": (4090, 2, 0, 15),
    "Solar_Wf1_ExtWT_Mindestlaufzeit": (4092, 3, 1, 15),
    "Solar_Wf1_ExtWT_ZieltemperaturSekundaer": (4109, 500, 150, 950),
    "Solar_Wf1_ExtWT_dTein": (4112, 60, 10, 200),
    "Solar_Wf1_ExtWT_dTaus": (4115, 40, 5, 195),
    "Solar_Wf1_ExtWT_dTAnstieg": (4121, 20, 10, 300),
    "Solar_Sp1_Vorrang": (3600, 1, 1, 5),
    "Solar_Spreizladung_dTDifferenz": (3425, 300, 200, 900),
    "Anlage_Wf6_Waermeaustausch_HMinMax": (7912, 20, 5, 100),
    "Solar_Sp1_dTein": (3579, 60, 10, 200),
    "Solar_Sp1_dTaus": (3582, 40, 5, 195),
    "Solar_Sp1_dTsoll": (3585, 100, 15, 300),
    "Solar_Sp1_Hmax": (3594, 20, 1, 100),
    "Solar_Sp1_Anstieg": (3597, 20, 10, 200),
    "Solar_Sp1_tMin": (3601, 30, 0, 300),
    "Solar_Sp1_MinDrehzahl": (3602, 30, 20, 100),
    "Solar_Pendelpause": (3418, 2, 1, 5),
    "Solar_Umwaelzzeit": (3419, 15, 1, 60),
    "Solar_Pausendrehzahl": (3421, 30, 20, 100),
    "Solar_Pumpenverzoegerung": (3423, 15, 5, 600),
    "Solar_Wf1_Bypass_dTein": (3908, 60, 10, 200),
    "Solar_Wf1_Bypass_dTaus": (3911, 40, 5, 195),
    "Solar_Wf1_CsBypass_Einstrahlung": (3991, 200, 100, 500),
    "Solar_Wf1_CsBypass_Verzoegerung": (3992, 120, 10, 300),
    "Solar_Wf1_Zieltemperatur_Zieltemperatur": (4344, 600, 200, 1100),
    "Solar_Wf1_Zieltemperatur_Anstieg": (4347, 20, 10, 200),
    "Heizung_Wf1_Zirkulation_TEin": (11408, 400, 100, 590),
    "Heizung_Wf1_Zirkulation_TAus": (11411, 600, 110, 600),
}
# This peer deliberately models the selected-unit parent contract. It is
# independent software evidence, not a physical observation of this encoding.
COMPOUND_NAMES = (
    "Heizung_Heizkreis1_Raumthermostat1_dTRaum",
    "Heizung_Wf3_BwVorerwaermung_dTMax",
    "Heizung_Wf3_BwVorerwaermung_dTAus",
    "Heizung_Wf3_BwVorerwaermung_dTEin",
    "Anlage_Wf5_Funktionsblock_Anstieg",
    "Anlage_Wf5_Funktionsblock_dTSoll",
    "Anlage_Wf5_Funktionsblock_dTAus",
    "Anlage_Wf5_Funktionsblock_dTEin",
    "Heizung_Heizkreis1_Energiesparbetrieb_dTAus",
    "Solar_Spreizladung_dTDifferenz",
    "Heizung_RelaisAnforderung1_Ausgang_dTSollVorlauf",
    "Heizung_RelaisAnforderung1_Ausgang_Vorlauf_dTHysterese",
    "Anlage_Wf6_Waermeaustausch_HMinMax",
    "Heizung_Heizkreis1_Mischer_dTEin",
    "Heizung_Heizkreis1_Mischer_dTAus",
    "Anlage_Wf2_Feststoffkessel_Anstieg",
    "Anlage_Wf2_Feststoffkessel_dTEin",
    "Anlage_Wf2_Feststoffkessel_dTAus",
    "Anlage_Wf2_Feststoffkessel_dTSoll",
    "Solar_Sp1_dTein",
    "Solar_Sp1_dTaus",
    "Solar_Sp1_dTsoll",
    "Solar_Sp1_Hmax",
    "Solar_Sp1_Anstieg",
    "Anlage_Wf3_RLBeimischung_dTEin",
    "Anlage_Wf3_RLBeimischung_dTAus",
    "Anlage_Wf3_RLBeimischung_dTSoll",
    "Solar_Wf1_Bypass_dTein",
    "Solar_Wf1_Bypass_dTaus",
    "Solar_Wf1_Zieltemperatur_Anstieg",
    "Solar_Wf1_ExtWT_dTein",
    "Solar_Wf1_ExtWT_dTaus",
    "Solar_Wf1_ExtWT_dTAnstieg",
    "Heizung_Heizkreis1_Raumthermostat1_dTAbsenkung",
    "Heizung_Heizkreis1_Nachheizung_dTEin",
    "Heizung_Heizkreis1_Nachheizung_dTAus",
)
COMPOUND_ALIASES = {
    name + suffix: (CONFIG_SETTINGS[name][0] + delta, CONFIG_SETTINGS[name][0], factor)
    for name in COMPOUND_NAMES
    for suffix, delta, factor in (("_K", 1, 1), ("_R", 2, 2))
}
COMPOUND_PARENTS = {CONFIG_SETTINGS[name][0] for name in COMPOUND_NAMES}
TEMPERATURE_NAMES = (
    "Heizung_Heizkreis1_Raumthermostat1_TRaum",
    "Heizung_RelaisPumpe1_Anlauf_TAnlauf",
    "Heizung_Wf3_BwVorerwaermung_TMax",
    "Anlage_Wf2_Feststoffkessel_Zieltemperatur_TZiel",
    "Anlage_Wf5_Funktionsblock_TTh2Aus",
    "Anlage_Wf5_Funktionsblock_TTh2Ein",
    "Anlage_Wf5_Funktionsblock_TTh1Aus",
    "Anlage_Wf5_Funktionsblock_TTh1Ein",
    "Anlage_Wf7_Ruecklaufanhebung_TSommerAus",
    "Anlage_Wf2_Feststoffkessel_TMax",
    "Anlage_Wf2_Feststoffkessel_TMin",
    "Heizung_Wf1_Zirkulation_TEin",
    "Heizung_Wf1_Zirkulation_TAus",
    "Solar_Wf1_Zieltemperatur_Zieltemperatur",
    "Solar_Wf1_ExtWT_ZieltemperaturSekundaer",
    "Heizung_Heizkreis1_TSommerTag",
    "Heizung_Heizkreis1_TSommerNacht",
    "Heizung_RelaisPumpe1_Nachlauf_TNachlauf",
    "Heizung_Heizkreis1_Heizsystem_Gerade_TAussen1",
    "Heizung_Heizkreis1_Heizsystem_Gerade_TVorlauf1",
    "Heizung_Heizkreis1_Heizsystem_Gerade_TAussen2",
    "Heizung_Heizkreis1_Heizsystem_Gerade_TVorlauf2",
    "Heizung_Heizkreis1_Heizsystem_Raum_TStart",
    "Anlage_Wf1_Mischer_TZiel",
    "Heizung_Heizkreis1_Kuehlung_Aussen_TAussen",
    "Heizung_Heizkreis1_Kuehlung_Kuehlsystem_TVorlauf",
    "Heizung_Heizkreis1_Kuehlung_Kuehlsystem_TAussen1",
    "Heizung_Heizkreis1_Kuehlung_Kuehlsystem_TVorlauf1",
    "Heizung_Heizkreis1_Kuehlung_Kuehlsystem_TAussen2",
    "Heizung_Heizkreis1_Kuehlung_Kuehlsystem_TVorlauf2",
    "Solar_Sp1_Tsoll",
    "Solar_Sp1_Tmax",
    "Heizung_Wf2_ThBwErwaermung_TEin",
    "Heizung_Wf2_ThBwErwaermung_TAus",
    "Solar_Kol1_Tmin",
)
TEMPERATURE_PARENTS = {CONFIG_SETTINGS[name][0] for name in TEMPERATURE_NAMES}
TEMPERATURE_ALIASES = {
    name + suffix: (CONFIG_SETTINGS[name][0] + delta, CONFIG_SETTINGS[name][0], delta)
    for name in TEMPERATURE_NAMES
    for suffix, delta in (("_C", 1), ("_F", 2))
}


def temperature_wire(celsius_raw, fahrenheit):
    # Test values use exactly representable temperatures in both unit variants.
    # This is a peer fixture, not a claim about physical vendor rounding.
    return celsius_raw * 9 // 5 + 320 if fahrenheit else celsius_raw


ROOM_SETPOINT = 13824


def room_setpoint_wire(raw, source_fahrenheit, target_fahrenheit):
    """Fixture-only unit switching; active native values remain exact.

    Inactive aliases use the nearest valid grid point. This deterministic peer
    policy does not establish the vendor's physical cross-unit rounding.
    """
    if source_fahrenheit == target_fahrenheit:
        return raw
    if target_fahrenheit:
        return 20 * round((raw * 9 / 5 + 320) / 20)
    return 10 * round((raw - 320) * 5 / 90)


def validate_room_setpoint(raw, fahrenheit):
    """Independently enforce the pinned native room setpoint grid."""
    low, high, step = (500, 860, 20) if fahrenheit else (100, 300, 10)
    assert low <= raw <= high and (raw - low) % step == 0
    return raw


class Peer:
    """Network-side test state; never connect to site devices."""

    temperature = (42.0, "°C")
    relationship_temperatures: ClassVar[dict[int, float]] = {}
    secondary_unknown = False
    secondary_product = "KM2"
    secondary_filtered_reads = 0
    secondary_timed = False
    generic_filtered_reads: ClassVar[Counter] = Counter()
    temperature_missing = False
    controller_packet_missing = False
    temperature_refused = False
    refuse_after_save = None
    refused_dependency_reads = 0
    packet_timestamp = None
    snapshot_timestamp = None
    all_packet_timestamps = False
    post_write_renewal = None
    # Optional independent stress fixture; default peer behavior is unchanged.
    paced_wire = None
    paced_acquiring = threading.Event()
    paced_last_release = 0.0
    paced_renewal_gap = 2.5
    paced_http: ClassVar[Counter] = Counter()
    temperature_reads = 0
    temperature_parent_reads = 0
    temperature_parent_vbus = 430
    temperature_vbus = 437
    module_temperature_packets: ClassVar[dict[str, tuple[float, str]]] = {}
    module_temperature_reads = 0
    module_temperature_vbus = 381
    thermal_power = (1000.0, "W")
    hqm_fields: ClassVar[dict[str, tuple[str, str, float]]] = {}
    hqm_power_missing = False
    hqm_reads = 0
    hqm_power_lookups = 0
    mode = 4
    em_mode = 2
    em_speed_control = 1
    em_actual_speed = None
    # Opt-in actual output packet fixture; no addressed command equivalents.
    output_fields: ClassVar[dict[str, dict[str, int]]] = {}
    output_missing: ClassVar[set[str]] = set()
    heating_packet_fields: ClassVar[dict[str, tuple[str, str, float]]] = {}
    em_present = True
    unused_module_commands = False
    observed_module_commands = False
    presence_lookup = True
    module_packet_timestamp = None
    absent_em_write_attempts = 0
    unresolved_presence_lookups = 0
    deny = False
    authentication_denials = 0
    deny_http = False
    deny_http_data = False
    gateway_serial = "isolated-gateway"
    # Opt-in independent KM2 2.0.8 receive-only stream fixture. Ordinary
    # legacy/candidate comparative peer workloads are unchanged.
    streaming_test = False
    stream_temperature_raw = None
    stream_http_polls = 0
    passive_connections = 0
    passive_loss_closures = 0
    passive_command_attempts = 0
    writes = 0
    saves = 0
    settings: ClassVar[dict[int, int]] = {
        56: 1,
        60: 0,
        61: 0,
        62: 0,
        63: 0,
        **{index: value for index, value, _, _ in CONFIG_SETTINGS.values()},
    }
    persistent_file = None
    weekly_file = None
    weekly_words: ClassVar[dict[int, list[int]]] = {
        18419: [0x50482820, -1, -1],
        18420: [-48326, -1, -1],
        **{index: [-1, -1, -1] for index in range(18432, 18439)},
        **{index: [-1, -1, -1] for index in range(18445, 18452)},
    }
    bulk_saves = 0
    fail_bulk_subindex = None
    drop_discovery_response = False
    drop_relay_response = False
    silence_relay_response = False
    drop_next_offer = False
    deny_offers = False
    denied_offers = 0
    hold_next_offer = False
    hold_next_grant = False
    offer_waiting = threading.Event()
    offer_release = threading.Event()
    soak_hold_lookup = None
    soak_held_grant = None
    soak_failed_grant = None
    soak_hold_expired = False
    events: ClassVar[list[str]] = []
    extra_lookups: ClassVar[dict[int, int]] = {}
    extra_values: ClassVar[dict[int, int]] = {}
    release_silence = 0
    release_other_first = False
    release_offer_after_write = False
    release_offer_count = 0
    redundant_release_commands = 0
    silent_offers = 0
    failed_release_sessions = 0
    sessions = 0
    active_connections: ClassVar[set[tuple[str, int]]] = set()
    keep_connected = False
    grants = 0
    reads = 0
    lookups = 0
    cadence_trace = None
    owner = threading.Lock()


# Index immutable wire aliases once; read mutable peer state at request time.
# Preserve the original precedence (temperature aliases, temperature parents,
# differential aliases/parents, weekly words, volatile, persistent, base).
_COMPOUND_BY_INDEX = {
    index: (parent, factor) for index, parent, factor in COMPOUND_ALIASES.values()
}
_TEMPERATURE_BY_INDEX = {
    index: (parent, delta) for index, parent, delta in TEMPERATURE_ALIASES.values()
}


def peer_scalar(index):
    Peer.reads += 1
    if index == 224:
        return Peer.temperature_parent_vbus
    if index == 225:
        return Peer.temperature_vbus
    if index == 920:
        return Peer.module_temperature_vbus
    if index == 2169:
        return Peer.em_speed_control
    if index in _TEMPERATURE_BY_INDEX:
        parent, delta = _TEMPERATURE_BY_INDEX[index]
        if parent == ROOM_SETPOINT:
            return room_setpoint_wire(
                Peer.settings[parent], Peer.settings[60], delta == 2
            )
        return temperature_wire(Peer.settings[parent], delta == 2)
    if index == ROOM_SETPOINT:
        return Peer.settings[index]
    if index in TEMPERATURE_PARENTS:
        return temperature_wire(Peer.settings[index], Peer.settings[60])
    if index in _COMPOUND_BY_INDEX:
        parent, factor = _COMPOUND_BY_INDEX[index]
        return Peer.settings[parent] * factor
    if index in COMPOUND_PARENTS:
        return Peer.settings[index] * (1 + Peer.settings[60])
    if index in Peer.weekly_words:
        return Peer.weekly_words[index][0]
    if index in Peer.extra_values:
        return Peer.extra_values[index]
    if index in Peer.settings:
        return Peer.settings[index]
    return {
        0: CHANGESET,
        86: 1,
        RELAY: Peer.mode,
        2015: 0,
        191: 1,
        193: int(Peer.em_present),
        EM_RELAY: Peer.em_mode,
    }[index]


def semantic_hash(name):
    value = 0
    for byte in name.encode("ascii"):
        value = (value * 33 + byte) & 0x7FFFFFFF
    return value


def live_packet(address):
    header = struct.pack("<HHBHB", 0x10, address, 0x10, 0x100, 1)
    frame = bytes([1, 2, 3, 4, 0])
    return (
        b"\xaa"
        + header
        + bytes([127 - (sum(header) & 127)])
        + frame
        + bytes([127 - (sum(frame) & 127)])
    )


def additional_relays():
    """Populate other verified local/EM mappings independently of the driver."""
    for prefix, indices, existing in (
        ("Relais_Regler", (1977, 1991, 2005, 2019, 2033), RELAY),
        ("Relais_Modul1", (2173, 2187, 2201, 2215, 2229), EM_RELAY),
    ):
        for number, index in enumerate(indices, 1):
            if index == existing:
                continue
            Peer.extra_lookups[semantic_hash(f"{prefix}_R{number}_Handbetrieb")] = index
            Peer.extra_lookups[semantic_hash(f"{prefix}_R{number}_ODrehzahl")] = (
                index - 4
            )
            Peer.extra_values[index] = 2
            Peer.extra_values[index - 4] = number % 2


# Independent fixture: exact BX Plus 2.08 catalogue indices and native SET
# byte evidence. The peer models the candidate word order, not proof of a
# physical controller's multiword mapping or persistence.
TIMER_VALUES = {
    "Heizung_Heizkreis1_Raumthermostat1_SchaltuhrNr": (13849, 3),
    "Heizung_Wf1_SchaltuhrNr": (11346, 2),
    "Wsu3_Belegt": (18440, 1),
    "Wsu3_Schaltuhr_Woche_Initialisiert": (18444, 1),
    "Wsu3_Schaltuhr_Woche_TagMo_Daten": (18445, -1),
    "Wsu3_Schaltuhr_Woche_TagDi_Daten": (18446, -1),
    "Wsu3_Schaltuhr_Woche_TagMi_Daten": (18447, -1),
    "Wsu3_Schaltuhr_Woche_TagDo_Daten": (18448, -1),
    "Wsu3_Schaltuhr_Woche_TagFr_Daten": (18449, -1),
    "Wsu3_Schaltuhr_Woche_TagSa_Daten": (18450, -1),
    "Wsu3_Schaltuhr_Woche_TagSo_Daten": (18451, -1),
    "Anlage_Wf8_SchaltuhrNr": (8377, 2),
    "Wsu2_Belegt": (18427, 1),
    "Wsu2_Schaltuhr_Woche_Initialisiert": (18431, 1),
    "Wsu2_Schaltuhr_Woche_TagMo_Daten": (18432, -1),
    "Wsu2_Schaltuhr_Woche_TagDi_Daten": (18433, -1),
    "Wsu2_Schaltuhr_Woche_TagMi_Daten": (18434, -1),
    "Wsu2_Schaltuhr_Woche_TagDo_Daten": (18435, -1),
    "Wsu2_Schaltuhr_Woche_TagFr_Daten": (18436, -1),
    "Wsu2_Schaltuhr_Woche_TagSa_Daten": (18437, -1),
    "Wsu2_Schaltuhr_Woche_TagSo_Daten": (18438, -1),
    "Wsu1_Belegt": (18414, 1),
    "Wsu1_Schaltuhr_Woche_Initialisiert": (18418, 1),
    "Wsu1_Schaltuhr_Woche_TagMo_Daten": (18419, 0x50482820),
    "Wsu1_Schaltuhr_Woche_TagDi_Daten": (18420, -48326),
    "Anlage_Wf1_SchaltuhrNr": (6620, 1),
    "Anlage_Wf1_OSchaltuhr": (6574, 0),
    "Anlage_Wf4_Type": (7312, 9),
    "Anlage_Wf4_Aktiviert_Modus": (7319, 1),
    "Anlage_Wf4_OSchaltuhr": (7327, 1),
    "Anlage_Wf4_SchaltuhrNr": (7373, 1),
}


def additional_configuration():
    # Independent full reference pool: inactive references are zero.
    for slot in range(1, 17):
        for family, base, stride in (
            ("Anlage_Wf", 6620, 251),
            ("Heizung_Wf", 11346, 151),
        ):
            name = f"{family}{slot}_SchaltuhrNr"
            index = base + stride * (slot - 1)
            Peer.extra_lookups[semantic_hash(name)] = index
            Peer.extra_values[index] = 0
    for slot in range(1, 8):
        root = f"Heizung_Heizkreis{slot}"
        index = 13817 + 495 * (slot - 1)
        Peer.extra_lookups[semantic_hash(root + "_SchaltuhrNr")] = index
        Peer.extra_values[index] = 0
        for room in range(1, 6):
            name = f"{root}_Raumthermostat{room}_SchaltuhrNr"
            ref = index + 32 * room
            Peer.extra_lookups[semantic_hash(name)] = ref
            Peer.extra_values[ref] = 0
    for name, (index, value) in CONFIG_SELECTORS.items():
        Peer.extra_lookups[semantic_hash(name)] = index
        Peer.extra_values[index] = value
    for name, (index, _, _, _) in CONFIG_SETTINGS.items():
        Peer.extra_lookups[semantic_hash(name)] = index
    for name, (index, _, _) in {**COMPOUND_ALIASES, **TEMPERATURE_ALIASES}.items():
        Peer.extra_lookups[semantic_hash(name)] = index
    # Independent native hardware fixtures, not capture-filter settings.
    # Exact indices are corroborated by the pinned vendor archive tests.
    hardware = {
        "Relais_Virtuell_R1_AktorFunktion": (2517, 0x103),
        "Sensor_Virtuell_Hk1_Moeglich": (1697, 1),
        "Sensor_Virtuell_Hk1_Status": (1698, 7),
    }
    for name, (index, value) in {**TIMER_VALUES, **hardware}.items():
        Peer.extra_lookups[semantic_hash(name)] = index
        Peer.extra_values[index] = value


def datagram(destination, source, command, index=0, value=0):
    """Independent VBus 2.0 frame encoder."""
    payload = struct.pack("<Hi", index, value)
    body = (
        struct.pack("<HHBH", destination, source, 0x20, command)
        + bytes(x & 127 for x in payload)
        + bytes([sum((x >> 7) << i for i, x in enumerate(payload))])
    )
    return bytes([170]) + body + bytes([127 - (sum(body) & 127)])


def stream_temperature_packet(raw):
    """Independent VBus 1.0 frame with one signed tenth-degree field."""
    header = struct.pack("<HHBHB", 0x10, ADDRESS, 0x10, 0x100, 1)
    payload = struct.pack("<h", raw) + bytes(2)
    frame = bytes(x & 127 for x in payload) + bytes(
        [sum((x >> 7) << i for i, x in enumerate(payload))]
    )
    return (
        b"\xaa"
        + header
        + bytes([127 - (sum(header) & 127)])
        + frame
        + bytes([127 - (sum(frame) & 127)])
    )


class VBusHandler(socketserver.StreamRequestHandler):
    def passive_stream(self):
        Peer.passive_connections += 1
        try:
            while Peer.streaming_test:
                if select.select([self.connection], [], [], 0.1)[0]:
                    if self.rfile.read(1):
                        Peer.passive_command_attempts += 1
                    return
                raw = Peer.stream_temperature_raw
                if raw is None:
                    Peer.passive_loss_closures += 1
                    return
                self.wfile.write(stream_temperature_packet(raw))
        except (ConnectionResetError, BrokenPipeError):
            return

    def handle(self):
        self.wfile.write(b"+HELLO\r\n")
        if self.rfile.readline() != b"PASS local-test\r\n" or Peer.deny:
            Peer.authentication_denials += 1
            self.wfile.write(b"-DENIED\r\n")
            return
        self.wfile.write(b"+OK\r\n")
        if self.rfile.readline() != b"DATA\r\n":
            return
        self.wfile.write(b"+OK\r\n")
        if Peer.streaming_test:
            # RPT active KM2 connections send the documented post-DATA
            # blank line; the independent passive observer sends no bytes.
            if not select.select([self.connection], [], [], 0.5)[0]:
                self.passive_stream()
                return
            assert self.rfile.read(2) == b"\r\n"
        if Peer.deny_offers:
            Peer.denied_offers += 1
            return
        if Peer.drop_next_offer:
            Peer.drop_next_offer = False
            return
        if Peer.silent_offers:
            Peer.silent_offers -= 1
            threading.Event().wait(20.2)
            return
        if Peer.hold_next_offer:
            Peer.hold_next_offer = False
            Peer.offer_waiting.set()
            assert Peer.offer_release.wait(timeout=10)
        Peer.sessions += 1
        self.granted = False
        self.keep_connected = Peer.keep_connected
        Peer.active_connections.add(self.client_address)
        try:
            self.exchange()
        except (ConnectionResetError, BrokenPipeError):
            # Closing an idle socket with queued passive traffic can reset TCP.
            # Do not hide unexpected interruption of an active grant.
            if self.granted:
                raise
        finally:
            self._release_grant()
            Peer.active_connections.discard(self.client_address)
            if Peer.paced_wire is not None:
                Peer.paced_acquiring.clear()

    def _acquire_grant(self):
        assert not self.granted
        assert Peer.owner.acquire(blocking=False), "overlapping bus owners"
        self.granted = True
        self.paced_grant = Peer.paced_wire
        if self.paced_grant is not None:
            Peer.paced_acquiring.clear()
        Peer.grants += 1
        if Peer.hold_next_grant:
            Peer.hold_next_grant = False
            Peer.offer_waiting.set()
            assert Peer.offer_release.wait(timeout=10), "Wire grant hold expired"
        self.cadence_grant = None
        trace = Peer.cadence_trace
        if trace is not None:
            self.cadence_grant = {
                "grant": Peer.grants,
                "start": time.monotonic(),
                "end": None,
                "lookup_hashes": [],
                "read_indices": [],
                "read_responses": [],
            }
            trace.append(self.cadence_grant)

    def _release_grant(self):
        if self.granted:
            if self.cadence_grant is not None:
                self.cadence_grant["end"] = time.monotonic()
                self.cadence_grant = None
            self.granted = False
            if self.paced_grant is not None:
                Peer.paced_last_release = time.monotonic()
            Peer.owner.release()

    def exchange(self):
        relay_changed = False
        bulk_active = False
        resync_pending = False
        soak_grant = None
        if Peer.paced_wire is not None:
            Peer.paced_acquiring.set()
            time.sleep(Peer.paced_wire[0])
        self.wfile.write(datagram(0, ADDRESS, 0x0500))
        while True:
            if self.keep_connected and not self.granted:
                while not select.select([self.connection], [], [], 0.1)[0]:
                    if not Peer.owner.locked():
                        self.wfile.write(datagram(0, ADDRESS, 0x0500))
            frame = self.rfile.read(16)
            if not frame:
                return
            if not self.granted:
                if Peer.deny_offers:
                    Peer.denied_offers += 1
                    return
                self._acquire_grant()
            assert len(frame) == 16 and frame[0] == 170
            assert sum(frame[1:]) & 127 == 127
            destination, source, proto, command = struct.unpack("<HHBH", frame[1:8])
            assert (destination, source, proto) == (ADDRESS, 0x20, 0x20)
            payload = bytes(
                x | (((frame[14] >> i) & 1) << 7) for i, x in enumerate(frame[8:14])
            )
            index, value = struct.unpack("<Hi", payload)
            if self.paced_grant is not None:
                time.sleep(
                    self.paced_grant[2] if command == 0x0600 else self.paced_grant[1]
                )
            if self.cadence_grant is not None:
                if command == 0x1100:
                    self.cadence_grant["lookup_hashes"].append(
                        (time.monotonic(), value)
                    )
                elif command == 0x0300:
                    self.cadence_grant["read_indices"].append((time.monotonic(), index))
            if command == 0x1100:
                Peer.lookups += 1
                if value == Peer.soak_hold_lookup:
                    # Only this actual read-only Discovery grant can consume
                    # the hold and release fault, even on a retained socket.
                    Peer.soak_hold_lookup = None
                    soak_grant = Peer.soak_held_grant = Peer.grants
                    Peer.offer_waiting.set()
                    if not Peer.offer_release.wait(timeout=10):
                        Peer.soak_hold_expired = True
                        raise AssertionError("Discovery grant hold expired")
                if value == semantic_hash("Wmz1_Leistung_W"):
                    Peer.hqm_power_lookups += 1
                if value == 613666522:
                    Peer.events.append("missing")
                if value == 463603356 and (
                    Peer.silence_relay_response or resync_pending
                ):
                    # Silence every retransmission within this grant. Only
                    # release and a fresh offer on the same connection end
                    # the injected response fault.
                    Peer.silence_relay_response = False
                    resync_pending = True
                    continue
                if value == 463603356 and Peer.drop_relay_response:
                    Peer.drop_relay_response = False
                    return
                if value == 613666522 and Peer.drop_discovery_response:
                    Peer.drop_discovery_response = False
                    return
                index = {
                    1222011281: 86,
                    463603356: RELAY,
                    530579973: 2015,
                    1121009828: 191,
                    1682631798: 193,
                    1215980970: EM_RELAY,
                    152651155: 2169,
                    852441249: 56,
                    156054146: 60,
                    124814937: 61,
                    1011665082: 62,
                    1893665643: 63,
                }.get(value, Peer.extra_lookups.get(value, 0))
                if value == 1682631798 and not Peer.presence_lookup:
                    Peer.unresolved_presence_lookups += 1
                    index = 0
                response = datagram(source, ADDRESS, 0x1101, index, value)
            elif command == 0x0300:
                if index == RELAY and (Peer.silence_relay_response or resync_pending):
                    Peer.reads += 1
                    Peer.silence_relay_response = False
                    resync_pending = True
                    continue
                if index == RELAY and Peer.drop_relay_response:
                    Peer.reads += 1
                    Peer.drop_relay_response = False
                    return
                if index == 225:
                    Peer.temperature_reads += 1
                if index == 224:
                    Peer.temperature_parent_reads += 1
                if index == 920:
                    Peer.module_temperature_reads += 1
                if index in (17279, 17280, 17283, 17284, 17291, 17292, 17315, 17346):
                    Peer.hqm_reads += 1
                refused = index == 225 and Peer.temperature_refused
                try:
                    value = peer_scalar(index)
                except KeyError:
                    # An unmapped peer index is a correlated read refusal, not
                    # a socket failure or an invented successful zero value.
                    value = 0
                    refused = True
                fault = Peer.refuse_after_save
                if fault is not None and index == fault[0] and Peer.saves >= fault[1]:
                    if fault[2]:
                        Peer.refuse_after_save = (fault[0], fault[1], fault[2] - 1)
                    else:
                        refused = True
                        Peer.refused_dependency_reads += 1
                if self.cadence_grant is not None:
                    self.cadence_grant["read_responses"].append((index, value, refused))
                response = datagram(
                    source, ADDRESS, 0x4300 if refused else 0x0100, index, value
                )
            elif command in (0x0301, 0x0302):
                Peer.reads += 1
                assert index in Peer.weekly_words
                subindex = command & 0xFF
                if index == 18420 and subindex == 2:
                    response = datagram(source, ADDRESS, 0x4302, index)
                else:
                    response = datagram(
                        source,
                        ADDRESS,
                        0x0100 | subindex,
                        index,
                        Peer.weekly_words[index][subindex],
                    )
            elif command == 0x1300:
                response = datagram(source, ADDRESS, 0x1301, index, 0x08)
            elif command == 0x1400:
                assert not bulk_active and value > 0
                bulk_active = True
                response = datagram(source, ADDRESS, 0x1401, index)
            elif command in (0x1500, 0x1501, 0x1502):
                assert bulk_active and index == 18419
                assert Peer.extra_values[18414] == Peer.extra_values[18418] == 1
                assert Peer.extra_values[7373] == 1
                subindex = command & 0xFF
                # Native bulk writes mutate immediately; no staging buffer.
                Peer.weekly_words[index][subindex] = value
                if Peer.fail_bulk_subindex == subindex:
                    Peer.fail_bulk_subindex = None
                    return
                response = datagram(source, ADDRESS, 0x1600 | subindex, index)
            elif command == 0x1402:
                assert bulk_active
                bulk_active = False
                Peer.bulk_saves += 1
                temporary = Peer.weekly_file.with_suffix(".tmp")
                temporary.write_text(json.dumps(Peer.weekly_words), encoding="utf-8")
                temporary.replace(Peer.weekly_file)
                response = datagram(source, ADDRESS, 0x1403, index)
            elif command == 0x0200:
                if index == RELAY:
                    assert value in (0, 2, 4)
                    Peer.mode = value
                elif index == 1977:
                    assert Peer.extra_values[1973] == 1
                    assert value in (0, 1, 2, 3)
                    Peer.extra_values[index] = value
                elif index == 2612:
                    assert Peer.extra_values[2602] == 7
                    assert value in (0, 2, 4)
                    Peer.extra_values[index] = value
                else:
                    if index == EM_RELAY and not Peer.em_present:
                        Peer.absent_em_write_attempts += 1
                    assert index == EM_RELAY and Peer.em_present
                    assert value in (
                        (0, 1, 2, 3) if Peer.em_speed_control else (0, 2, 4)
                    )
                    Peer.em_mode = value
                Peer.writes += 1
                relay_changed = True
                Peer.events.append("relay_write")
                response = datagram(source, ADDRESS, 0x0100, index, value)
            elif command == 0x0400:
                assert index in Peer.settings
                bounds = {
                    idx: (low, high) for idx, _, low, high in CONFIG_SETTINGS.values()
                }
                low, high = bounds.get(index, (0, 1))
                stored_value = value
                if index in COMPOUND_PARENTS:
                    factor = 1 + Peer.settings[60]
                    assert value % factor == 0
                    stored_value = value // factor
                    step = (
                        5
                        if index
                        in (
                            3579,
                            3582,
                            3585,
                            7912,
                            10778,
                            7261,
                            7264,
                            3908,
                            3911,
                            4347,
                            4112,
                            4115,
                            13747,
                            13750,
                        )
                        else 10
                    )
                    if index in (14168, 14171):
                        step = 1
                    assert stored_value % step == 0
                    proposed = {
                        parent: stored_value
                        if parent == index
                        else Peer.settings[parent]
                        for parent in COMPOUND_PARENTS
                    }
                    if index in (14168, 14171):
                        assert proposed[14168] >= proposed[14171] + 5
                    elif index in (10770, 10778):
                        assert Peer.extra_values[10724] == 1
                        assert Peer.extra_values[10727] == 1
                        assert Peer.extra_values[10744] == 1
                        assert 1 <= Peer.extra_values[10745] <= 4
                        if index == 10778:
                            assert Peer.extra_values[10773] == 1
                            assert Peer.extra_values[10775] > 0
                    elif index == 3425:
                        assert Peer.extra_values[3439] == Peer.settings[3424] == 1
                        assert Peer.extra_values[3416] == 20201
                        assert (
                            Peer.extra_values[3452] > 0 and Peer.extra_values[3536] > 0
                        )
                        assert (
                            Peer.extra_values[3576] > 0 and Peer.extra_values[3612] > 0
                        )
                        assert Peer.settings[3604] == Peer.settings[3640] == 1
                    elif index == 7912:
                        assert Peer.extra_values[7814] == 5
                        assert Peer.extra_values[7821] == 1
                        assert all(Peer.extra_values[i] > 0 for i in (7831, 7835, 7847))
                    elif index in (3579, 3582, 3585):
                        assert Peer.extra_values[3452] > 0
                        assert Peer.extra_values[3536] > 0
                        assert Peer.extra_values[3576] > 0
                        assert Peer.settings[3604] == 1
                        assert proposed[3582] < proposed[3579] < proposed[3585]
                    elif index in (7261, 7264, 7267):
                        assert Peer.extra_values[7061] == 11
                        assert Peer.extra_values[7068] == 1
                        assert all(
                            Peer.extra_values[i] > 0
                            for i in (7078, 7082, 7086, 7094, 7102)
                        )
                        assert proposed[7261] > proposed[7264]
                    elif index in (3908, 3911):
                        assert Peer.settings[3888] == 1
                        assert Peer.extra_values[3894] in (0, 1)
                        assert Peer.extra_values[3896] > 0
                        assert Peer.extra_values[3900] > 0
                        assert Peer.extra_values[3452] > 0
                        assert Peer.extra_values[3893] == 3
                        assert (
                            Peer.extra_values[3536] > 0 and Peer.extra_values[3550] > 0
                        )
                        assert proposed[3908] > proposed[3911]
                    elif index in (4112, 4115, 4121):
                        assert proposed[4112] >= proposed[4115] + 5
                        if index == 4121:
                            assert Peer.settings[4091] == 1
                            assert Peer.extra_values[4098] > 0
                    elif index in (13747, 13750):
                        assert proposed[13750] >= proposed[13747] + 5
                    elif index == 13830:
                        assert Peer.extra_values[13819] == 1
                        assert Peer.settings[13820] == 1
                        assert Peer.extra_values[13821] == 1
                        assert Peer.extra_values[13823] == 0
                        assert Peer.extra_values[13834] > 0
                    elif index == 4347:
                        assert Peer.settings[4335] == 1
                        assert Peer.extra_values[4341] > 0
                        assert Peer.extra_values[3452] > 0
                        assert Peer.extra_values[3536] > 0
                        assert Peer.extra_values[3576] > 0 and Peer.settings[3604] == 1
                    elif index in (6914, 6917, 6920):
                        assert proposed[6917] < proposed[6914] < proposed[6920]
                    elif index == 13827:
                        assert Peer.extra_values[13819] == 1
                        assert Peer.settings[13820] == 1
                if index == ROOM_SETPOINT:
                    assert Peer.extra_values[13819] == 1
                    assert Peer.settings[13820] in (1, 2)
                    assert Peer.extra_values[13823] == 0
                    assert Peer.extra_values[13834] > 0
                    stored_value = validate_room_setpoint(value, Peer.settings[60])
                    if Peer.settings[60]:
                        low, high = 500, 860
                elif index in TEMPERATURE_PARENTS:
                    if index in (11408, 11411):
                        assert Peer.extra_values[11266] == 4
                        assert Peer.settings[11273] == 1
                        assert Peer.extra_values[11405] == 0
                    elif index == 11184:
                        assert Peer.extra_values[11166] == 2
                        assert Peer.extra_values[11169] == 1
                        assert Peer.extra_values[11171] > 0
                        assert Peer.settings[11183] == 1
                        assert Peer.extra_values[11189] > 0
                    elif index in (13741, 13744):
                        assert Peer.settings[13739] == 1
                        assert Peer.settings[13740] in (
                            (0, 1) if index == 13741 else (1,)
                        )
                        assert Peer.extra_values[13800] > 0
                    elif index == 4109:
                        assert Peer.settings[4091] == 1
                        assert Peer.extra_values[4098] > 0
                    elif index == 4344:
                        assert Peer.settings[4335] == 1
                        assert Peer.extra_values[4341] > 0
                        assert Peer.extra_values[3452] > 0
                        assert Peer.extra_values[3536] > 0
                        assert Peer.extra_values[3576] > 0 and Peer.settings[3604] == 1
                    elif index == 6629:
                        assert Peer.extra_values[6559] == 2
                        assert Peer.settings[6566] == 1
                        assert all(Peer.extra_values[i] > 0 for i in (6576, 6592, 6600))
                    elif index in (14072, 14076, 14080, 14083, 14086, 14089):
                        assert Peer.extra_values[13684] == 1
                        assert Peer.settings[13689] == 1
                        assert Peer.extra_values[13697] in (1, 2)
                        assert Peer.extra_values[14059] > 0
                        if index == 14072:
                            assert Peer.settings[14066] in (0, 2)
                            assert Peer.extra_values[13800] > 0
                        else:
                            assert Peer.extra_values[13796] > 0
                            assert Peer.extra_values[14075] == (
                                0 if index == 14076 else 1
                            )
                            if index != 14076:
                                assert Peer.extra_values[13800] > 0
                    elif index in (13979, 13982, 13985, 13988, 13991):
                        assert Peer.extra_values[13978] == (4 if index == 13991 else 3)
                        assert Peer.extra_values[13796] > 0
                        if index != 13991:
                            assert Peer.extra_values[13800] > 0
                    elif index in (6923, 6926, 6933):
                        assert Peer.extra_values[6810] == 6
                        assert Peer.settings[6817] == 1
                    if Peer.settings[60]:
                        assert (value - 320) * 5 % 9 == 0
                        stored_value = (value - 320) * 5 // 9
                    assert stored_value % 10 == 0
                    if index == 11408:
                        assert stored_value < Peer.settings[11411]
                    elif index == 11411:
                        assert stored_value > Peer.settings[11408]
                assert low <= stored_value <= high
                # Peer independently verifies installed program constraints.
                if index == 3600:
                    assert Peer.extra_values[3416] == 20201
                    assert Peer.extra_values[3576] > 0 and Peer.settings[3604] == 1
                    assert Peer.extra_values[3536] > 0 and Peer.extra_values[3452] > 0
                    assert 1 <= value <= 2
                if index in (18234, 18235):
                    assert Peer.extra_values[18227] == 1
                    assert all(Peer.extra_values[i] == 0 for i in range(18228, 18233))
                if index in (13991, 14174, 14175):
                    assert Peer.extra_values[13819] == 1
                    assert Peer.settings[13820] == 1
                    assert Peer.extra_values[13823] == 0
                    assert Peer.extra_values[13834] > 0
                    assert Peer.extra_values[13796] > 0
                    if index == 14174:
                        assert Peer.extra_values[13978] == 5
                    elif index == 14175:
                        assert Peer.extra_values[13978] in (4, 5)
                if index in (13719, 14168, 14171):
                    assert Peer.extra_values[13684] == 1
                    assert Peer.settings[13689] == 1
                    assert Peer.extra_values[13697] in (0, 2)
                    assert Peer.extra_values[13796] > 0
                    assert Peer.extra_values[13772] > 0
                    assert Peer.extra_values[13780] > 0
                if index in (10781, 10782):
                    assert Peer.extra_values[10724] == Peer.extra_values[10727] == 1
                    assert Peer.extra_values[10744] == Peer.extra_values[10773] == 1
                    assert 1 <= Peer.extra_values[10745] <= 4
                    assert Peer.extra_values[10775] > 0
                    if index == 10782:
                        assert value % 5 == 0
                if index == 10799:
                    assert Peer.extra_values[10724] == 1
                    assert Peer.extra_values[10727] == 1
                    assert Peer.settings[10798] == 1
                    assert Peer.extra_values[10734] == 1
                    assert Peer.extra_values[10735] > 0
                    assert value % 5 == 0
                if index == 7748:
                    assert Peer.extra_values[7563] == 9
                    assert Peer.settings[7570] == 1
                    assert Peer.settings[7747] == 1
                    assert Peer.extra_values[7596] > 0
                if index in (13747, 13750, 13715, 13717):
                    assert Peer.extra_values[13705] == Peer.extra_values[13708] == 1
                    assert Peer.extra_values[14003] > 0
                    assert Peer.extra_values[13804] > 0
                    if Peer.settings[13706] == 1:
                        assert Peer.extra_values[13808] > 0
                    else:
                        assert Peer.settings[13706] == 0
                    if index == 13715:
                        assert Peer.settings[13714] == 1
                    elif index == 13717:
                        assert Peer.settings[13716] == 1
                if index in (14099, 14100):
                    assert Peer.extra_values[13697] in (1, 2)
                    assert Peer.settings[14098] == 1
                    assert Peer.extra_values[14059] > 0 and value % 15 == 0
                if index in (10646, 10648, 10651):
                    assert Peer.extra_values[10607] == 1
                    assert Peer.extra_values[10614] > 0
                    if index == 10648:
                        assert Peer.settings[10647] == 1
                    elif index == 10651:
                        assert Peer.settings[10650] == 1 and value % 5 == 0
                if index == 11182:
                    assert Peer.extra_values[11166] == 2
                    assert Peer.extra_values[11169] == 1
                    assert Peer.extra_values[11171] > 0
                    assert Peer.settings[11178] == 2
                if index in (13700, 13701):
                    assert Peer.settings[13739] == Peer.settings[13740] == 1
                    assert Peer.extra_values[13800] > 0 and value % 15 == 0
                if index == 19063:
                    assert Peer.extra_values[68] == 1
                if index in (14014, 14509):
                    if index == 14509:
                        assert Peer.extra_values[14534] == 0
                    offset = index - 14014
                    assert Peer.extra_values[13684 + offset] == 1
                    assert Peer.settings[13689 + offset] == 1
                    if value == 4:
                        assert 1 <= Peer.settings[19063] <= 200
                    if value == 0:
                        assert (
                            not Peer.settings[14176 + offset]
                            or not Peer.settings[19063]
                        )
                if index in (3840, 3841, 3842, 3843):
                    assert Peer.extra_values[3416] == 20201
                    assert Peer.settings[3834] == 1
                    assert Peer.extra_values[3839] == 3
                    assert Peer.extra_values[3536] > 0
                    assert Peer.extra_values[3550] > 0
                    assert Peer.extra_values[3452] > 0
                    if index == 3840:
                        assert value % 30 == 0 and value + 30 <= Peer.settings[3841]
                    elif index == 3841:
                        assert value % 30 == 0 and value >= Peer.settings[3840] + 30
                    elif index == 3842:
                        assert value % 5 == 0
                if index in (4090, 4092, 4109, 4112, 4115, 4121):
                    assert Peer.extra_values[3416] == 20201
                    assert Peer.extra_values[4089] == 3
                    assert Peer.extra_values[4094] > 0 and Peer.extra_values[4102] > 0
                    assert Peer.extra_values[3452] > 0
                    assert Peer.extra_values[3576] > 0 and Peer.extra_values[3612] > 0
                    assert Peer.settings[3604] == Peer.settings[3640] == 1
                if index in (3991, 3992):
                    assert Peer.settings[3981] == 1
                    assert Peer.extra_values[3988] > 0
                    assert Peer.extra_values[3986] == 1
                    assert Peer.extra_values[3536] > 0 and Peer.extra_values[3452] > 0
                    if index == 3991:
                        assert value % 50 == 0
                if index in (7273, 7274):
                    assert Peer.extra_values[7061] == 11
                    assert Peer.extra_values[7068] == 1
                    assert all(
                        Peer.extra_values[i] > 0 for i in (7078, 7082, 7086, 7094, 7102)
                    )
                if index in (1974, 1975):
                    assert Peer.extra_values[1977] == 2
                    assert Peer.extra_values[1973] == 1
                    assert (
                        value <= Peer.settings[1975]
                        if index == 1974
                        else value >= Peer.settings[1974]
                    )
                if index in (2170, 2171):
                    assert Peer.em_present and Peer.em_mode == 2
                    assert Peer.extra_values[2167] == 2
                    assert (
                        value <= Peer.settings[2171]
                        if index == 2170
                        else value >= Peer.settings[2170]
                    )
                if index in (17274, 17275):
                    assert Peer.settings[17273] == 1
                if index in (3418, 3419, 3421, 3423):
                    assert Peer.extra_values[3452] > 0
                    assert Peer.extra_values[3536] > 0
                    assert Peer.extra_values[3576] > 0
                    assert Peer.settings[3604] == 1
                    if index == 3423:
                        assert Peer.settings[3422] == 1
                        assert value % 5 == 0
                    else:
                        assert Peer.extra_values[3612] > 0
                        assert Peer.settings[3640] == 1
                        assert Peer.settings[3417] == 0
                        if index == 3421:
                            assert Peer.settings[3420] == 1
                if index == 60:
                    Peer.settings[ROOM_SETPOINT] = room_setpoint_wire(
                        Peer.settings[ROOM_SETPOINT], Peer.settings[60], stored_value
                    )
                Peer.settings[index] = stored_value
                Peer.saves += 1
                Peer.events.append("save")
                temporary = Peer.persistent_file.with_suffix(".tmp")
                temporary.write_text(json.dumps(Peer.settings), encoding="utf-8")
                temporary.replace(Peer.persistent_file)
                response = datagram(source, ADDRESS, 0x0100, index, value)
            elif command == 0x0600:
                if resync_pending:
                    resync_pending = False
                    # Resume the native bus, then issue a new offer on this
                    # same authenticated connection. No mutation occurred.
                    self._release_grant()
                    self.wfile.write(live_packet(ADDRESS))
                    self.wfile.write(datagram(0, ADDRESS, 0x0500))
                    continue
                if soak_grant is not None:
                    assert Peer.grants == soak_grant and not relay_changed
                    Peer.soak_failed_grant = soak_grant
                    return
                if Peer.failed_release_sessions:
                    Peer.failed_release_sessions -= 1
                    return
                if Peer.release_silence:
                    Peer.release_silence -= 1
                    continue
                if Peer.release_offer_after_write and relay_changed:
                    # Regression: after a real write the master resumes with
                    # a fresh offer rather than a VBus 1.0 live-data packet.
                    packet = datagram(0, ADDRESS, 0x0500)
                    self._release_grant()
                    self.wfile.write(packet[:9])
                    threading.Event().wait(0.03)
                    self.wfile.write(packet[9:])
                    Peer.release_offer_count += 1
                    # The client must not send another command on this
                    # released session. It must close and acquire afresh.
                    self.connection.settimeout(3)
                    if self.rfile.read(16):
                        Peer.redundant_release_commands += 1
                    return
                packet = live_packet(ADDRESS)
                if Peer.release_other_first:
                    Peer.release_other_first = False
                    self.wfile.write(live_packet(0x6651))
                    # The controller's real frame is late and fragmented.
                    threading.Event().wait(1.7)
                    self._release_grant()
                    self.wfile.write(packet[:7])
                    threading.Event().wait(0.03)
                    self.wfile.write(packet[7:])
                else:
                    self._release_grant()
                    self.wfile.write(packet)
                if self.keep_connected:
                    relay_changed = False
                    continue
                return
            else:
                raise AssertionError(f"Unexpected command {command}")
            self.wfile.write(response)


class VBusServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def generic_snapshot(*, timed=False):
    """Independent observed-only gateway packet, not a vendor profile claim."""
    result = {
        "headers": [
            {
                "id": "00_0010_7FFE_0100",
                "description": "Unprofiled peer",
                "destination_name": "Broadcast",
                "source_name": "Unprofiled peer",
                "fields": [{"id": "000_2_0", "name": "Temperature S1", "unit": "°C"}],
            }
        ],
        "headersets": [
            {
                "packets": [
                    {
                        "header_index": 0,
                        "field_values": [{"field_index": 0, "raw_value": 42.0}],
                    }
                ]
            }
        ],
    }
    if timed:
        # The independent gateway renews its packet clock in real time.
        now = int(time.time())
        result["headersets"][0]["timestamp"] = now
        result["headersets"][0]["packets"][0]["timestamp"] = now
    return result


class HttpHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if Peer.deny_http:
            self.send_error(503)
            return
        port = self.server.server_port
        secondary = port == 18081
        product = (
            Peer.secondary_product if secondary else GENERIC_GATEWAYS.get(port, "KM2")
        )
        request = urlsplit(self.path)
        if request.path == "/dlx/download/live":
            assert product in ("DL2", "DL3")
            query = parse_qs(request.query)
            if product == "DL3" and query.get("sessionAuthPassword") != ["http-test"]:
                self.send_error(401)
                return
            if product == "DL3":
                assert query["sessionAuthUsername"] == ["admin"]
            else:
                assert "sessionAuthUsername" not in query
                assert "sessionAuthPassword" not in query
            if "filter" in query:
                if secondary:
                    assert query["filter"] == ["qualification & scope"]
                    Peer.secondary_filtered_reads += 1
                else:
                    assert query["filter"] == ["qualification-scope"]
                    Peer.generic_filtered_reads[port] += 1
            snapshot = generic_snapshot(timed=secondary and Peer.secondary_timed)
            self.send(json.dumps(snapshot).encode(), "application/json")
            return
        assert request.path == "/cgi-bin/get_resol_device_information"
        serial = (
            "isolated-secondary"
            if secondary
            else f"isolated-generic-{port}"
            if port in GENERIC_GATEWAYS
            else Peer.gateway_serial
        )
        version = "2.0.8" if Peer.streaming_test and port == 18080 else "2.0"
        data = (
            f'product = "{product}"\nvendor = "RESOL"\nserial = "{serial}"\n'
            f'version = "{version}"\nbuild = "test"\nname = "{product}"\nfeatures = "VBus"\n'
        )
        self.send(data.encode())

    def do_POST(self):
        assert self.path == "/cgi-bin/resol-webservice"
        if Peer.deny_http or Peer.deny_http_data:
            self.send_error(503)
            return
        raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
        request = ast.literal_eval(raw)[0]
        if request["method"] == "login":
            assert request["params"] == {"username": "admin", "password": "http-test"}
            result = {"authId": "test-auth"}
        elif Peer.streaming_test and request["method"] == "deviceGetState":
            assert request["params"] == {"authId": "test-auth"}
            result = {"serial": Peer.gateway_serial, "vsf1CacheId": "test-vsf"}
        elif Peer.streaming_test and request["method"] == "licensesGetFeatures":
            assert request["params"] == {"authId": "test-auth"}
            result = {
                f"de.resol.{name}": name == "vbus2"
                for name in ("modbus", "bacnet", "logging", "vpn", "vbus2")
            }
        else:
            assert request["method"] == "dataGetCurrentData"
            assert request["params"]["authId"] == "test-auth"
            if Peer.streaming_test and self.server.server_port == 18080:
                Peer.stream_http_polls += 1
            if (
                Peer.paced_wire is not None
                and self.server.server_port == 18080
                and Peer.packet_timestamp is not None
            ):
                # Healthy independent acquisition and the deliberate cache
                # stress model are distinct peer contracts. In the stress
                # model only a quiet wire window can renew a packet.
                now = int(time.time())
                Peer.snapshot_timestamp = now
                if now > Peer.packet_timestamp and (
                    Peer.paced_renewal_gap is None
                    or (
                        not Peer.owner.locked()
                        and not Peer.paced_acquiring.is_set()
                        and time.monotonic() - Peer.paced_last_release
                        >= Peer.paced_renewal_gap
                    )
                ):
                    Peer.packet_timestamp = now
                    Peer.paced_http["renewed"] += 1
                else:
                    Peer.paced_http["cached"] += 1
                Peer.paced_http["polls"] += 1
            renewal = Peer.post_write_renewal
            mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
            if (
                renewal is not None
                and self.server.server_port == 18080
                and not Peer.owner.locked()
                and Peer.packet_timestamp is not None
            ):
                if mutations != renewal["mutations"]:
                    if not renewal["waiting"]:
                        renewal["waiting"] = True
                        renewal["grants"] = Peer.grants
                        renewal["cached"] += 1
                        Peer.snapshot_timestamp += 1
                    elif not renewal.get("hold"):
                        renewal["waiting"] = False
                        renewal["mutations"] = mutations
                        renewal["renewed"] += 1
                        Peer.packet_timestamp = Peer.snapshot_timestamp + 1
                        Peer.snapshot_timestamp = Peer.packet_timestamp
                        renewal["renewed_at"] = time.monotonic()
                elif renewal["renewed"] and not renewal.get("hold"):
                    # After the deliberate cached window, the independent
                    # controller resumes broadcasting. Do not freeze the
                    # first renewed packet until another parameter mutation.
                    # Advance its existing gateway epoch by elapsed time,
                    # not by the number of HTTP requests or HA's wall clock.
                    elapsed = int(time.monotonic() - renewal["renewed_at"])
                    if elapsed > 0:
                        Peer.packet_timestamp += elapsed
                        Peer.snapshot_timestamp = Peer.packet_timestamp
                        renewal["renewed_at"] += elapsed
                        renewal["renewed"] += 1
            result = {
                "headers": [
                    {
                        "id": "00_0010_7112_0100",
                        "description": "BX Plus",
                        "destination_name": "Broadcast",
                        "source_name": "DeltaSol BX Plus",
                        "fields": [
                            {
                                "id": "000_2_0",
                                "name": "Temperature S1",
                                "unit": Peer.temperature[1],
                            },
                            {"id": "043_1_0", "name": "Relay 4", "unit": "%"},
                        ],
                    }
                ],
                "headersets": [
                    {
                        "packets": [
                            {
                                "field_values": [
                                    {"raw_value": Peer.temperature[0]},
                                    {"raw_value": 100},
                                ]
                            }
                        ]
                    }
                ],
            }
            if Peer.packet_timestamp is not None:
                result["headersets"][0]["packets"][0]["timestamp"] = (
                    Peer.packet_timestamp
                )
            if Peer.snapshot_timestamp is not None:
                result["headersets"][0]["timestamp"] = Peer.snapshot_timestamp
            if Peer.temperature_missing:
                result["headers"][0]["fields"].pop(0)
                result["headersets"][0]["packets"][0]["field_values"].pop(0)
            for number, value in Peer.relationship_temperatures.items():
                result["headers"][0]["fields"].append(
                    {
                        "id": f"{2 * (number - 1):03d}_2_0",
                        "name": f"Temperature S{number}",
                        "unit": "°C",
                    }
                )
                result["headersets"][0]["packets"][0]["field_values"].append(
                    {"raw_value": value}
                )
            hqm = dict(Peer.hqm_fields)
            if not Peer.hqm_power_missing:
                hqm["004_4_0"] = ("Power", Peer.thermal_power[1], Peer.thermal_power[0])
            result["headers"].append(
                {
                    "id": "00_0010_7131_0100",
                    "description": "HQM #1",
                    "destination_name": "Broadcast",
                    "source_name": "DeltaSol BX Plus [HQM #1]",
                    "fields": [
                        {"id": field, "name": name, "unit": unit}
                        for field, (name, unit, _) in hqm.items()
                    ],
                }
            )
            result["headersets"][0]["packets"].append(
                {"field_values": [{"raw_value": value} for _, _, value in hqm.values()]}
            )
            if Peer.em_present:
                result["headers"].append(
                    {
                        "id": "00_7112_6651_0100",
                        "description": "EM #1",
                        "destination_name": "BX Plus",
                        "source_name": "EM #1",
                        "fields": [
                            {"id": "000_4_0", "name": "Temperature S1", "unit": "°C"}
                        ],
                    }
                )
                result["headersets"][0]["packets"].append(
                    {"field_values": [{"raw_value": 30.0}]}
                )
            for address, temperature in Peer.module_temperature_packets.items():
                result["headers"].append(
                    {
                        "id": f"00_0010_{address}_0100",
                        "description": "EM #1 temperature",
                        "destination_name": "Broadcast",
                        "source_name": f"EM temperature {address}",
                        "fields": [
                            {
                                "id": "000_2_0",
                                "name": "Temperature S1",
                                "unit": temperature[1],
                            }
                        ],
                    }
                )
                result["headersets"][0]["packets"].append(
                    {"field_values": [{"raw_value": temperature[0]}]}
                )
                if address == "7E61" and Peer.em_actual_speed is not None:
                    result["headers"][-1]["fields"].append(
                        {"id": "012_1_0", "name": "Relay R1 speed", "unit": "%"}
                    )
                    result["headersets"][0]["packets"][-1]["field_values"].append(
                        {"raw_value": Peer.em_actual_speed}
                    )
            if Peer.heating_packet_fields:
                result["headers"].append(
                    {
                        "id": "00_0010_7121_0100",
                        "description": "Heating circuit 1",
                        "destination_name": "Broadcast",
                        "source_name": "BX Plus HC1",
                        "fields": [
                            {"id": field, "name": label, "unit": unit}
                            for field, (
                                label,
                                unit,
                                _,
                            ) in Peer.heating_packet_fields.items()
                        ],
                    }
                )
                result["headersets"][0]["packets"].append(
                    {
                        "field_values": [
                            {"raw_value": value}
                            for _, _, value in Peer.heating_packet_fields.values()
                        ]
                    }
                )
            if Peer.output_fields:
                for header, packet in zip(
                    result["headers"], result["headersets"][0]["packets"], strict=True
                ):
                    address = header["id"].split("_")[2]
                    if address not in Peer.output_fields:
                        continue
                    fields = header["fields"]
                    values = packet["field_values"]
                    retained = [
                        (field, value)
                        for field, value in zip(fields, values, strict=True)
                        if field["id"] not in Peer.output_fields[address]
                    ]
                    fields[:] = [field for field, _ in retained]
                    values[:] = [value for _, value in retained]
                    for field, value in Peer.output_fields[address].items():
                        if f"{address}/{field}" not in Peer.output_missing:
                            name = {
                                ("7112", "043_1_0"): "Relay 4",
                                ("7E61", "012_1_0"): "Relay R1 speed",
                            }.get((address, field), f"Output {field}")
                            fields.append({"id": field, "name": name, "unit": "%"})
                            values.append({"raw_value": value})
            if Peer.all_packet_timestamps and Peer.packet_timestamp is not None:
                for packet in result["headersets"][0]["packets"]:
                    packet["timestamp"] = Peer.packet_timestamp
            if Peer.module_packet_timestamp is not None:
                for header, packet in zip(
                    result["headers"], result["headersets"][0]["packets"], strict=True
                ):
                    if header["id"].split("_")[2] == "6651":
                        packet["timestamp"] = Peer.module_packet_timestamp
            if Peer.unused_module_commands or Peer.observed_module_commands:
                # The actual KM2 bulk HTTP representation: BX Plus emits
                # commands even to module addresses that never return data.
                addresses = ([0x6651] if Peer.observed_module_commands else []) + (
                    list(range(0x6652, 0x6656)) if Peer.unused_module_commands else []
                )
                for address in addresses:
                    fields = {}
                    for number in range(5):
                        for channel in range(2):
                            offset = 8 * number + 4 * channel
                            fields[f"{offset:03d}_1_0"] = ("Speed", "%", 0)
                            fields[f"{offset + 1:03d}_3_0"] = ("Timer", "s", 0)
                    for number in range(6):
                        fields[f"{40 + number:03d}_1_0"] = ("Output type", "", 0)
                    result["headers"].append(
                        {
                            "id": f"00_{address:04X}_7112_0200",
                            "description": "Module command",
                            "destination_name": f"EM #{address - 0x6650}",
                            "source_name": "DeltaSol BX Plus",
                            "fields": [
                                {"id": field, "name": name, "unit": unit}
                                for field, (name, unit, _) in fields.items()
                            ],
                        }
                    )
                    packet = {
                        "field_values": [
                            {"raw_value": value} for _, _, value in fields.values()
                        ],
                    }
                    # Legacy gateway snapshots may omit timestamps entirely.
                    # Retain the deliberately stale command timestamp when supplied.
                    if Peer.snapshot_timestamp is not None:
                        packet["timestamp"] = Peer.snapshot_timestamp - 55
                    result["headersets"][0]["packets"].append(packet)
            if Peer.controller_packet_missing and self.server.server_port == 18080:
                # The gateway still answers successfully with independent
                # sources. Remove every BX Plus controller source packet,
                # preserving exact header/packet alignment.
                remaining = [
                    (header, packet)
                    for header, packet in zip(
                        result["headers"],
                        result["headersets"][0]["packets"],
                        strict=True,
                    )
                    if header["id"].split("_")[2] != "7112"
                ]
                result["headers"] = [header for header, _ in remaining]
                result["headersets"][0]["packets"] = [packet for _, packet in remaining]
            if self.server.server_port in GENERIC_GATEWAYS or (
                Peer.secondary_unknown and self.server.server_port == 18081
            ):
                result = generic_snapshot()
        self.send(json.dumps([{"result": result}]).encode(), "application/json")

    def send(self, data, content_type="text/plain"):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def qualification_origin(hass):
    """Use HA's effective HTTP configuration, not a guessed listening port."""
    api = hass.config.api
    assert api is not None, "Qualification HTTP API was not configured"
    assert api.port == 18123, f"Unexpected qualification HTTP port: {api.port}"
    return f"http://127.0.0.1:{api.port}"


async def native_dashboard_request(
    hass, user, command, *, response_timeout=15, **payload
):
    from aiohttp import ClientSession

    token = await hass.auth.async_create_refresh_token(
        user, client_id=qualification_origin(hass) + "/"
    )
    access_token = hass.auth.async_create_access_token(token)
    try:
        async with (
            ClientSession() as session,
            session.ws_connect(qualification_origin(hass) + "/api/websocket") as ws,
        ):
            assert (await ws.receive_json())["type"] == "auth_required"
            await ws.send_json({"type": "auth", "access_token": access_token})
            assert (await ws.receive_json())["type"] == "auth_ok"
            await ws.send_json({"id": 1, "type": command, **payload})
            response = await ws.receive_json(timeout=response_timeout)
            assert response["id"] == 1
            return response
    finally:
        hass.auth.async_remove_refresh_token(token)


async def confirm_qualification_http(store, *, initial_boot):
    """Confirm the isolated HA HTTP trial, not any product configuration."""
    if store.pending is not None:
        assert initial_boot, "Unexpected pending HTTP config after initial boot"
        assert store.active_config_type == "pending"
        assert store.pending["server_port"] == 18123
        assert store.pending["server_host"] == ["127.0.0.1"]
        assert store.pending["error"] is None
        # This is the same native operation as http/config/promote. Only call
        # it after the real HTTP and WebSocket endpoints have responded.
        await store.async_promote_pending()
    assert store.active_config_type == "stable"
    assert store.stable["server_port"] == 18123
    assert store.stable["server_host"] == ["127.0.0.1"]
    assert store.pending is None and store.revert_deadline is None
    assert store.yaml_migration_done


def qualification_fixture_names():
    """Independent peer's real archive discovery subset; not a contract filter."""
    return {
        "Schema",
        "Relais_Regler_R4_Handbetrieb",
        "AutoSommerWinterzeit",
        "TemperatureHysteresisSelector",
        "FlowSelector",
        "PressureSelector",
        "EnergySelector",
        # The archive appends this verified abstract parent when its exact
        # C/F children are present; the independent peer need not resolve it.
        "Heizung_Heizkreis1_TVorlaufSoll",
        *CONFIG_SELECTORS,
        *CONFIG_SETTINGS,
        *COMPOUND_ALIASES,
        *TEMPERATURE_ALIASES,
        *TIMER_VALUES,
    }


def qualification_capture_filter():
    from custom_components.deltasol.discovery import ConfigurationCapture

    original_base = ConfigurationCapture.base_candidates
    names = qualification_fixture_names()

    def qualification_base(capture):
        base = original_base.__get__(capture, type(capture))
        if capture.catalog.matches(ADDRESS, CHANGESET):
            return tuple(d for d in base if d.name in names)
        return base

    return patch.object(
        ConfigurationCapture, "base_candidates", property(qualification_base)
    )


def small_capture_catalog():
    """Reuse the same read-only fixture in developer and release lifecycle tests."""
    from custom_components.deltasol.catalog import Catalog, Definition

    return Catalog(
        "isolated-test-catalogue",
        (
            Definition(
                "Schema", 86, "unspecified", "Number", {"type_chain": ["Number"]}
            ),
            Definition(
                "Relais_Regler_R4_Handbetrieb", RELAY, "volatile", "Handbetrieb", {}
            ),
            Definition("Missing", 123, "unspecified", None, {}),
            Definition("Password", 124, "persistent", "Number", {}, "sensitive"),
            Definition("Bedienercode", 55, "unspecified", "Number", {}),
        ),
    )


def vbus_owner(runtime):
    """Read the native VBus owner, including the pinned predecessor package."""
    if hasattr(runtime, "vbus_coordinator"):
        return runtime.vbus_coordinator
    return runtime.relay_coordinator


async def await_parameter_start(entry):
    """Wait for parameter readiness only in tests that need native controls."""
    task = getattr(entry.runtime_data, "parameter_start_task", None)
    if task is not None:
        await task


async def native_reload_while_startup_waits(hass, entry, sensor, reload):
    """Hold only the replacement owner's first offer, never the retiring one."""
    import resource

    from homeassistant.config_entries import ConfigEntryState

    previous = vbus_owner(entry.runtime_data)
    owner_type = type(previous)
    expected = float(hass.states.get(sensor).state)
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    refresh = owner_type._async_update_data
    restore = owner_type._async_restore_initial_observations
    armed = None
    started = time.monotonic()
    phases = {}
    loop = asyncio.get_running_loop()
    heartbeat = None
    heartbeat_samples = 0
    peak_loop_delay = 0.0
    expected_heartbeat = loop.time() + 0.1

    def observe_loop_delay():
        nonlocal heartbeat, heartbeat_samples, peak_loop_delay, expected_heartbeat
        now = loop.time()
        peak_loop_delay = max(peak_loop_delay, now - expected_heartbeat)
        heartbeat_samples += 1
        expected_heartbeat = now + 0.1
        heartbeat = loop.call_at(expected_heartbeat, observe_loop_delay)

    def phase_times():
        return {key: round(stamp - started, 3) for key, stamp in phases.items()}

    async def hold_startup(owner):
        nonlocal armed
        if owner is not previous and armed is None:
            assert previous.closing and previous.runtime.closing
            assert owner is vbus_owner(entry.runtime_data)
            armed = owner
            phases["replacement_refresh"] = time.monotonic()
            Peer.hold_next_offer = True
        return await refresh(owner)

    async def observe_restore(owner):
        if owner is armed:
            phases["restore_started"] = time.monotonic()
        try:
            return await restore(owner)
        finally:
            if owner is armed:
                phases["restore_finished"] = time.monotonic()

    Peer.offer_waiting.clear()
    Peer.offer_release.clear()
    assert not Peer.hold_next_offer
    heartbeat = loop.call_at(expected_heartbeat, observe_loop_delay)
    try:
        try:
            with (
                patch.object(owner_type, "_async_update_data", new=hold_startup),
                patch.object(
                    owner_type,
                    "_async_restore_initial_observations",
                    new=observe_restore,
                ),
            ):
                try:
                    reload_started = time.monotonic()
                    assert await asyncio.wait_for(reload(), timeout=8)
                    reload_elapsed = time.monotonic() - reload_started
                    # A cooperative timeout cannot fire during a blocked event loop.
                    assert reload_elapsed <= 8, {"reload_elapsed": reload_elapsed}
                except TimeoutError as error:
                    raise AssertionError(
                        {
                            "retiring_lock": previous._lock.locked(),
                            "retiring_closing": previous.closing,
                            "replacement_armed": armed is not None,
                            "offer_waiting": Peer.offer_waiting.is_set(),
                            "retiring_transport": previous.api.parameter_transport_health(),
                            "startup_phases_seconds": phase_times(),
                        }
                    ) from error
                phases["reload_finished"] = time.monotonic()
                retiring_tasks = {
                    name: task.done()
                    for name in (
                        "parameter_start_task",
                        "capture_task",
                        "observation_task",
                        "passive_catalog_task",
                    )
                    if (task := getattr(previous.runtime, name, None)) is not None
                }
                assert previous.closing and previous.runtime.closing
                assert all(retiring_tasks.values()), retiring_tasks
                runtime = entry.runtime_data
                replacement = vbus_owner(runtime)
                task = runtime.parameter_start_task
                assert await asyncio.to_thread(Peer.offer_waiting.wait, 5), {
                    "startup_phases_seconds": phase_times(),
                    "replacement_armed": armed is replacement,
                    "startup_done": task.done() if task is not None else None,
                    "http_current": runtime.coordinator.last_update_success,
                    "parameter_error": str(replacement.last_exception),
                    "replacement_transport": replacement.api.parameter_transport_health(),
                }
                phases["offer_observed"] = time.monotonic()
                print("NATIVE_TIMING replacement startup", phase_times(), flush=True)
                assert armed is vbus_owner(entry.runtime_data)
                assert armed is not previous
                assert entry.state == ConfigEntryState.LOADED
                assert not entry.runtime_data.parameter_start_task.done()
                assert float(hass.states.get(sensor).state) == expected
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        finally:
            Peer.hold_next_offer = False
            Peer.offer_release.set()
        await await_parameter_start(entry)
        phases["startup_finished"] = time.monotonic()
        assert entry.runtime_data is runtime
        assert entry.state == ConfigEntryState.LOADED
        assert float(hass.states.get(sensor).state) == expected
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        print(
            "NATIVE_CONTRACT replacement owner startup independent of HTTP PASS",
            flush=True,
        )
    finally:
        heartbeat.cancel()
        peak_loop_delay = max(peak_loop_delay, loop.time() - expected_heartbeat)
        print(
            "NATIVE_TIMING restart resource evidence",
            {
                "startup_phases_seconds": phase_times(),
                "heartbeat_samples": heartbeat_samples,
                "peak_loop_delay_seconds": round(peak_loop_delay, 3),
                "process_peak_rss_kib": resource.getrusage(
                    resource.RUSAGE_SELF
                ).ru_maxrss,
            },
            flush=True,
        )


async def qualify_http_ready(hass, *, initial_boot):
    """Fail at startup if the real HTTP/frontend/WebSocket endpoints are absent."""
    from aiohttp import ClientError, ClientSession, ClientTimeout
    from homeassistant.const import MAJOR_VERSION, MINOR_VERSION

    origin = qualification_origin(hass)
    async with ClientSession(timeout=ClientTimeout(total=5)) as session:
        async with asyncio.timeout(30):
            while True:
                try:
                    async with session.get(origin + "/") as response:
                        assert response.status == 200, "HA frontend not served"
                    async with session.ws_connect(origin + "/api/websocket") as ws:
                        message = await ws.receive_json(timeout=5)
                        assert message["type"] == "auth_required"
                    break
                except (ClientError, TimeoutError):
                    await asyncio.sleep(0.25)
    if (MAJOR_VERSION, MINOR_VERSION) >= (2026, 11):
        from homeassistant.components.http.config import async_get_and_load_store

        store = await async_get_and_load_store(hass)
        await confirm_qualification_http(store, initial_boot=initial_boot)
        print("ISOLATED_HA HTTP config stable; no pending trial", flush=True)
    print(f"ISOLATED_HA HTTP/frontend/WebSocket ready at {origin}", flush=True)


def require_browser_panel(entry, panels):
    """Check the real installed-panel prerequisite before starting Chrome."""
    assert entry is not None and entry.options.get("enable_dashboard", False), (
        "Browser journey requires an enabled installation"
    )
    assert getattr(entry.runtime_data, "dashboard_registered", False), (
        "Enabled installation has not registered its dashboard"
    )
    assert "resol" in panels, "RESOL panel absent from native HA registry"


async def qualify_native_browser(
    hass,
    user,
    entry_id,
    *,
    heating_mode=None,
    history_sensor=None,
    numeric_control=None,
    numeric_peer_index=None,
    schedule_control=None,
    readonly_control=None,
    relay_output=None,
    exercise_relay=False,
    module_relay=False,
    generic=False,
    function_readings=None,
):
    """Exercise the installed panel in a real HA frontend, not mocked callWS."""
    from aiohttp import ClientError, ClientSession
    from homeassistant.components.frontend import DATA_PANELS

    entry = hass.config_entries.async_get_entry(entry_id)
    require_browser_panel(entry, hass.data.get(DATA_PANELS, {}))
    minimum_http = entry.options.get(
        "scan_interval", entry.data.get("scan_interval", 0)
    )
    origin = qualification_origin(hass)
    refresh = await hass.auth.async_create_refresh_token(user, client_id=origin + "/")
    token_data = {
        "hassUrl": origin,
        "clientId": origin + "/",
        "access_token": hass.auth.async_create_access_token(refresh),
        "refresh_token": refresh.token,
        "expires_in": 1800,
        "expires": int(time.time() * 1000) + 1800000,
        "token_type": "Bearer",
    }
    async with ClientSession() as session:
        # A previous journey's navigation and page teardown must not race
        # the next login. Each journey uses its own disposable browser page.
        async with session.put(
            "http://127.0.0.1:9222/json/new?about:blank"
        ) as response:
            response.raise_for_status()
            page = await response.json()
        async with session.ws_connect(page["webSocketDebuggerUrl"]) as ws:
            counter = 0
            navigation_requests = None

            async def cdp(method, **params):
                nonlocal counter
                counter += 1
                await ws.send_json({"id": counter, "method": method, "params": params})
                async with asyncio.timeout(20):
                    while True:
                        result = await ws.receive_json()
                        if (
                            navigation_requests is not None
                            and result.get("method") == "Network.webSocketFrameSent"
                        ):
                            # Only the ordinary RESOL command type is needed.
                            # Never retain authentication tokens or payloads.
                            try:
                                message = json.loads(
                                    result["params"]["response"]["payloadData"]
                                )
                                kind = (
                                    message.get("type", "")
                                    if isinstance(message, dict)
                                    else ""
                                )
                            except (ValueError, KeyError, TypeError):
                                kind = ""
                            if isinstance(kind, str) and kind.startswith("deltasol/"):
                                navigation_requests.append(kind)
                        if result.get("id") == counter:
                            if "error" in result:
                                raise AssertionError(
                                    f"Browser command failed: {method}"
                                )
                            return result["result"]

            async def evaluate(expression):
                result = await cdp(
                    "Runtime.evaluate",
                    expression=expression,
                    returnByValue=True,
                    awaitPromise=True,
                )
                if "exceptionDetails" in result:
                    raise AssertionError("Browser panel evaluation failed")
                return result["result"].get("value")

            panel_lookup = """const find = (root, selector='deltasol-dashboard') => {
              const direct = root.querySelector(selector);
              if (direct) return direct;
              for (const node of root.querySelectorAll('*')) {
                if (node.shadowRoot) {
                  const found = find(node.shadowRoot, selector);
                  if (found) return found;
                }
              }
              return null;
            };"""
            find_panel = panel_lookup + "const p = find(document);"
            # Measure the actual native document from its navigation time origin,
            # before any CDP polling or interaction. A following animation frame
            # is a paint opportunity, not a claim about compositor pixels.
            overview_probe = (
                panel_lookup
                + f"const expected={json.dumps(entry_id)};"
                + """
                const timing = {
                  shell_ready_ms:null, shell_next_frame_ms:null,
                  overview_ready_ms:null, overview_next_frame_ms:null,
                  target_selected:null,
                  viewport:{width:innerWidth,height:innerHeight,dpr:devicePixelRatio}
                };
                globalThis.resolOverviewTiming = timing;
                let host, selected;
                const visible = node => !!node && !node.closest('[inert]') &&
                  node.getClientRects().length > 0 &&
                  getComputedStyle(node).visibility === 'visible';
                const observe = () => {
                  if (timing.stopped) return;
                  if (document.visibilityState === 'visible') {
                    if (!host?.isConnected) host = find(document);
                    const root = host?.shadowRoot;
                    const selector = root?.querySelector('#installation');
                    const tab = root?.querySelector(
                      '[data-tab="overview"][aria-current="page"]');
                    const shell = visible(selector) && visible(tab) &&
                      visible(root.querySelector('[data-refresh]'));
                    const network = root?.querySelector('.network');
                    const usable = shell && !!selector.value && visible(network) &&
                      [...network.querySelectorAll('[data-network-object]')]
                        .some(button => !button.disabled && visible(button));
                    const now = performance.now();
                    if (shell) {
                      if (timing.shell_ready_ms === null)
                        timing.shell_ready_ms = now;
                      else if (timing.shell_next_frame_ms === null)
                        timing.shell_next_frame_ms = now;
                    } else if (timing.shell_next_frame_ms === null) {
                      timing.shell_ready_ms = null;
                    }
                    if (usable) {
                      if (timing.overview_ready_ms === null ||
                          selected !== selector.value) {
                        selected = selector.value;
                        timing.overview_ready_ms = now;
                      } else {
                        timing.overview_next_frame_ms = now;
                        timing.target_selected = selected === expected;
                        return;
                      }
                    } else {
                      timing.overview_ready_ms = null;
                    }
                  }
                  requestAnimationFrame(observe);
                };
                customElements.whenDefined('deltasol-dashboard').then(
                  () => requestAnimationFrame(observe));
                """
            )

            async def panel(expression):
                return await evaluate("(()=>{" + find_panel + expression + "})()")

            async def ready(expression, *, timeout=90):
                last_error = None
                try:
                    async with asyncio.timeout(timeout):
                        while True:
                            try:
                                result = await panel(expression)
                                if result:
                                    return result
                            except AssertionError as err:
                                # Navigation can replace the document.
                                last_error = str(err)
                            await asyncio.sleep(0.25)
                except TimeoutError as err:
                    details = await panel(
                        "return {path:location.pathname,document:document.readyState,"
                        "panel:!!p,loaded:!!p?.loaded,loading:!!p?.loading,"
                        "connected:!!p?.isConnected,context:!!p?.current(),"
                        "installations:p?.installations?.length??0,"
                        "notice:p?.notice||'',feedback:p?.feedback?.()||'',"
                        "pending:!!p?.pending,"
                        "action:(()=>{const a=p?.actions?.get(p.context);"
                        "return a?{id:a.id,pending:a.pending,message:a.message}:null;})(),"
                        "tab:p?.tab||null,"
                        "haConnected:p?._hass?.connected??null,"
                        "projectionUnavailable:!!p?.projectionUnavailable,"
                        "documentFocused:document.hasFocus(),"
                        "visibility:document.visibilityState,"
                        "search:!!p?.shadowRoot?.querySelector('#technical-search'),"
                        "searchInert:!!p?.shadowRoot?.querySelector('#technical-search')"
                        "?.closest('[inert]'),"
                        "activeElement:document.activeElement?.localName,"
                        "panelActiveElement:p?.shadowRoot?.activeElement?.id||null,"
                        "pointer:globalThis.resolQualificationPointer??null,"
                        "nativeDialogOpen:!!find(document,'ha-more-info-dialog')?._open,"
                        "nativeDialogEntity:!!find(document,'ha-more-info-dialog')?._entityId,"
                        "nativeModal:!!find(document,'dialog:modal'),"
                        "nativeFrontend:!!find(document,'home-assistant')};"
                    )
                    raise AssertionError(
                        f"Native browser condition not reached: {expression}; "
                        f"last evaluation error: {last_error}; state: {details}"
                    ) from err

            async def close_native_more_info():
                # HA's close request changes _open before the adaptive
                # dialog finishes closing, clears its entity and releases
                # browser focus. Wait for that native lifecycle, not just
                # the request flag; never remove a modal or override focus.
                await panel(
                    "find(document,'ha-more-info-dialog').closeDialog();return true;"
                )
                await ready(
                    "const dialog=find(document,'ha-more-info-dialog');"
                    "return !dialog||(!dialog._open&&!dialog._entityId"
                    "&&!find(dialog.shadowRoot,'dialog:modal'));"
                )

            async def focus_native_search():
                # Exercise a genuine browser pointer action after HA has
                # completed its native modal transition. A successful
                # programmatic click of an element behind a modal would
                # not establish usability.
                await cdp("Page.bringToFront")
                # Resolve the current hit target after scroll/layout and
                # native structural updates. A DOM query alone cannot prove
                # that a nested shadow-root input receives the pointer.
                point = await ready(
                    "return (async()=>{"
                    "const search=p?.shadowRoot.querySelector('#technical-search');"
                    "if(!search||search.disabled||search.closest('[inert]')"
                    "||p.projectionUnavailable||!document.hasFocus()"
                    "||find(document,'dialog:modal'))return false;"
                    "search.scrollIntoView({block:'center',inline:'nearest',"
                    "behavior:'instant'});"
                    "await new Promise(resolve=>requestAnimationFrame("
                    "()=>requestAnimationFrame(resolve)));"
                    "if(!search.isConnected||"
                    "p.shadowRoot.querySelector('#technical-search')!==search"
                    "||!document.hasFocus())return false;"
                    "const r=search.getBoundingClientRect(),"
                    "x=r.x+r.width/2,y=r.y+r.height/2;"
                    "let hit=document.elementFromPoint(x,y);"
                    "while(hit?.shadowRoot){"
                    "const child=hit.shadowRoot.elementFromPoint(x,y);"
                    "if(!child||child===hit)break;hit=child;}"
                    "if(hit!==search)return false;"
                    "globalThis.resolQualificationPointer=null;"
                    "document.addEventListener('pointerdown',event=>{"
                    "const target=event.composedPath()[0];"
                    "globalThis.resolQualificationPointer={"
                    "target:target?.id||target?.localName,"
                    "expected:target===p.shadowRoot.querySelector("
                    "'#technical-search'),trusted:event.isTrusted};"
                    "},{capture:true,once:true});"
                    "return {x,y};})();"
                )
                await cdp(
                    "Input.dispatchMouseEvent",
                    type="mousePressed",
                    button="left",
                    clickCount=1,
                    **point,
                )
                await cdp(
                    "Input.dispatchMouseEvent",
                    type="mouseReleased",
                    button="left",
                    clickCount=1,
                    **point,
                )
                pointer = await panel("return globalThis.resolQualificationPointer;")
                assert pointer and pointer["expected"] and pointer["trusted"], (
                    "Native pointer did not reach the current search input",
                    point,
                    pointer,
                )
                await ready(
                    "const search=p?.shadowRoot.querySelector('#technical-search');"
                    "return !!search&&p.shadowRoot.activeElement===search;"
                )

            await cdp("Page.enable")
            # Seed only this isolated browser's native HA authentication
            # storage. Never log or persist these test credentials in GitHub.
            script = await cdp(
                "Page.addScriptToEvaluateOnNewDocument",
                source=(
                    f"if(location.origin==={json.dumps(origin)})"
                    "localStorage.setItem('hassTokens',"
                    f"{json.dumps(json.dumps(token_data))});"
                    f"if(location.origin==={json.dumps(origin)}"
                    "&&window===window.top){" + overview_probe + "}"
                ),
            )
            try:
                await cdp("Page.bringToFront")
                navigation_started = time.perf_counter()
                navigation = await cdp("Page.navigate", url=origin + "/resol")
                assert not navigation.get("errorText"), (
                    "Native browser navigation failed"
                )
                await ready("return !!p?.loaded && !!p.shadowRoot && !!p.current();")
                initial_ready_seconds = time.perf_counter() - navigation_started
                # Give the independent navigation probe a following frame
                # before changing the selected installation or tab.
                overview_timing = await evaluate(
                    "new Promise(resolve=>requestAnimationFrame(()=>"
                    "requestAnimationFrame(()=>{const timing="
                    "globalThis.resolOverviewTiming;"
                    "if(timing)timing.stopped=true;resolve(timing??null);})))"
                )
                print(
                    "NATIVE_BROWSER_STARTUP "
                    + json.dumps(
                        {
                            "admin": user.is_admin,
                            "generic": generic,
                            "warm_function_role": function_readings is not None,
                            "poll_ready_seconds": initial_ready_seconds,
                            "browser": overview_timing,
                        }
                    ),
                    flush=True,
                )
                if function_readings is not None:
                    assert (
                        overview_timing
                        and overview_timing["target_selected"] is True
                        and overview_timing["overview_next_frame_ms"] is not None
                    ), (
                        "Warm function role Overview timing unavailable",
                        overview_timing,
                    )
                # Instrument the actual installed panel for this existing
                # browser journey, not the production component or a mock.
                assert await panel(
                    "const stats={calls:0,total_ms:0,max_ms:0,body_replacements:0};"
                    "const original=p.render;"
                    "p.render=function(...args){"
                    "const body=this.shadowRoot?.querySelector('[data-dashboard-body]');"
                    "const child=body?.firstElementChild;const start=performance.now();"
                    "try{return original.apply(this,args);}finally{"
                    "const elapsed=performance.now()-start;stats.calls++;"
                    "stats.total_ms+=elapsed;stats.max_ms=Math.max(stats.max_ms,elapsed);"
                    "const next=this.shadowRoot?.querySelector('[data-dashboard-body]');"
                    "if(body&&(body!==next||child!==next?.firstElementChild))"
                    "stats.body_replacements++;}};"
                    "globalThis.resolRenderMetrics=stats;return true;"
                )
                assert await panel(
                    "const input=p.shadowRoot.querySelector('#installation');"
                    f"const id={json.dumps(entry_id)};"
                    "if(![...input.options].some(o=>o.value===id))return false;"
                    "if(input.value!==id){input.value=id;"
                    "input.dispatchEvent(new Event('change',{bubbles:true}));}"
                    "return p.current()?.id===id;"
                )
                assert await panel(
                    "return p.current().engineering==="
                    + json.dumps(user.is_admin)
                    + " && p.current().settings==="
                    + json.dumps(user.is_admin)
                    + ";"
                )
                if function_readings is not None:
                    # Reuse the installed browser, native authentication and
                    # public object navigation for the warm role journey.
                    await cdp("Network.enable")
                    navigation_requests = []
                    navigation_before = performance_counters()
                    navigation_started_at = time.monotonic()
                    tab_ms, card_ms = [], []

                    async def painted_action(body):
                        # Measure the actual native click to the next painted
                        # view, not Python/CDP round trip or render time alone.
                        measured = await panel(
                            "return (async()=>{const started=performance.now();"
                            + body
                            + "await new Promise(resolve=>requestAnimationFrame("
                            "()=>requestAnimationFrame(resolve)));"
                            "return performance.now()-started;})();"
                        )
                        assert isinstance(measured, (int, float)) and measured > 0, (
                            measured
                        )
                        return measured

                    for slot, readings in function_readings.items():
                        tab_ms.append(
                            await painted_action(
                                "p.shadowRoot.querySelector('[data-tab=overview]').click();"
                                "if(p.tab!=='overview')return false;"
                            )
                        )
                        card_ms.append(
                            await painted_action(
                                "const assets=p.current().objects.filter(a=>"
                                f"a.native_slot==={json.dumps(slot)});"
                                "if(assets.length!==1)return false;"
                                "const asset=assets[0];"
                                "const filter=asset.network_status==='inactive'"
                                "?'#show-inactive':asset.network_status==='unresolved'"
                                "?'#show-unresolved':null;"
                                "const input=filter&&p.shadowRoot.querySelector(filter);"
                                "if(input&&!input.checked)input.click();"
                                "const button=[...p.shadowRoot.querySelectorAll("
                                "'[data-open-object]')].find(b=>"
                                "b.dataset.openObject===asset.id);"
                                "if(!button)return false;button.click();"
                                "if(p.tab!=='devices'||p.object!==asset.id)return false;"
                            )
                        )
                        await ready(
                            "const card=[...p.shadowRoot.querySelectorAll("
                            "'[data-device-card]')].find(c=>c.dataset.deviceCard===p.object);"
                            "if(!card?.open)return false;"
                            f"const expected={json.dumps(readings)};"
                            "const roles=[...card.querySelectorAll('.function-role-reading')];"
                            "return expected.every(([id,role,value,unit,name,group])=>{"
                            "const matches=roles.filter(r=>{"
                            "const b=r.querySelector('[data-inspect]');"
                            "return b?.dataset.inspect===id&&"
                            "b.getAttribute('aria-label').includes(p.t(role))&&"
                            "r.closest('.function-condition')?.querySelector('h4')"
                            "?.textContent===p.t(group);});"
                            "if(matches.length!==1)return false;"
                            "const row=matches[0];"
                            "const reading=row.querySelector('[data-observation-value]');"
                            "return reading?.dataset.observationValue===id&&"
                            "reading.textContent===p.formatNumber(value)+' '+unit&&"
                            "(!name||row.textContent.includes(name))&&"
                            "!row.querySelector('[data-input]');})&&"
                            "expected.every(([id])=>roles.filter(r=>"
                            "r.querySelector('[data-inspect]')?.dataset.inspect===id).length"
                            "===expected.filter(e=>e[0]===id).length);"
                        )
                    # The normal scheduler continues throughout the journey.
                    # Record actual wire traffic separately and prove no
                    # browser-originated RESOL request from ordinary navigation.
                    # Flush queued CDP events before reading the request list.
                    await cdp("Runtime.evaluate", expression="true", returnByValue=True)
                    navigation_wire = performance_delta(
                        navigation_before, navigation_started_at
                    )
                    assert not navigation_requests, navigation_requests
                    assert tab_ms and len(tab_ms) == len(card_ms)
                    print(
                        "NATIVE_ORDINARY_NAVIGATION "
                        + json.dumps(
                            {
                                "tab_ms": tab_ms,
                                "card_ms": card_ms,
                                "tab_p95_ms": sorted(tab_ms)[
                                    (95 * len(tab_ms) - 1) // 100
                                ],
                                "card_p95_ms": sorted(card_ms)[
                                    (95 * len(card_ms) - 1) // 100
                                ],
                                "browser_resol_requests": navigation_requests,
                                "concurrent_wire": navigation_wire,
                            }
                        ),
                        flush=True,
                    )
                    navigation_requests = None
                    await cdp("Network.disable")
                    # Exercise the actual selected function at every panel
                    # width, not just the initial overview shell.
                    for width in (390, 768, 1280):
                        await cdp(
                            "Emulation.setDeviceMetricsOverride",
                            width=width,
                            height=900,
                            deviceScaleFactor=1,
                            mobile=width == 390,
                        )
                        assert await panel("p.render();return true;")
                        await ready(
                            "const main=p.shadowRoot.querySelector('main');"
                            "const card=[...p.shadowRoot.querySelectorAll('[data-device-card]')]"
                            ".find(c=>c.dataset.deviceCard===p.object);"
                            "return !!card?.open&&"
                            "main.scrollWidth<=p.getBoundingClientRect().width+2&&"
                            "card.scrollWidth<=card.clientWidth+2&&"
                            "!!card.querySelector('.function-role-reading');"
                        )
                    return
                for width in (390, 768, 1280):
                    await cdp(
                        "Emulation.setDeviceMetricsOverride",
                        width=width,
                        height=900,
                        deviceScaleFactor=1,
                        mobile=width == 390,
                    )
                    await panel("p.render();return true;")
                    assert await panel(
                        "return p.shadowRoot.querySelector('main').scrollWidth"
                        "<=p.getBoundingClientRect().width+2;"
                    ), f"Native HA panel overflows at width {width}"
                    if width == 390:
                        assert await panel(
                            "const b=p.shadowRoot.querySelector('[data-ha-menu]');"
                            "return !!b&&b.getBoundingClientRect().width>=44"
                            "&&!!b.getAttribute('aria-label');"
                        ), "Mobile HA navigation is missing"
                        # Exercise the actual HA shell, not a local mock menu.
                        await panel(
                            "p.dispatchEvent(new CustomEvent('hass-toggle-menu',"
                            "{bubbles:true,composed:true,detail:{open:false}}));"
                            "return true;"
                        )
                        await ready(
                            "const d=find(document,'ha-drawer,app-drawer');"
                            "return !!d&&!d.open;"
                        )
                        await panel(
                            "p.shadowRoot.querySelector('[data-ha-menu]').click();"
                            "return true;"
                        )
                        await ready(
                            "const d=find(document,'ha-drawer,app-drawer');"
                            "return !!d&&d.open;"
                        )
                        await panel(
                            "p.dispatchEvent(new CustomEvent('hass-toggle-menu',"
                            "{bubbles:true,composed:true,detail:{open:false}}));"
                            "return true;"
                        )
                        await ready(
                            "const d=find(document,'ha-drawer,app-drawer');"
                            "return !!d&&!d.open;"
                        )
                network_view = await panel(
                    "return !!p.shadowRoot.querySelector('[data-tab=devices]');"
                )

                async def open_entity(entity_id, legacy_tab):
                    """Follow public navigation in both exact packaged versions."""
                    if not network_view:
                        await panel(
                            f"p.shadowRoot.querySelector('[data-tab={legacy_tab}]')"
                            ".click();return true;"
                        )
                        return
                    target = json.dumps(entity_id)
                    await panel(
                        "p.shadowRoot.querySelector('[data-tab=overview]').click();"
                        "return true;"
                    )
                    # Ownership, navigation and content are separate contracts.
                    # Sparse native objects must not acquire empty detail groups.
                    owners = await panel(
                        "return p.current().objects.filter(a=>"
                        f"a.capabilities.some(row=>row.entity_id==={target}))"
                        ".map(a=>({id:a.id,status:a.network_status,category:a.category}));"
                    )
                    assert len(owners) == 1, (entity_id, "native ownership", owners)
                    owner = owners[0]
                    owner_id = json.dumps(owner["id"])
                    opened = await panel(
                        f"const asset=p.current().objects.find(a=>a.id==={owner_id});"
                        "if(!asset)return {reason:'owner withdrawn'};"
                        "const show=asset.network_status==='inactive'?'#show-inactive':"
                        "asset.network_status==='unresolved'?'#show-unresolved':null;"
                        "const filter=show&&p.shadowRoot.querySelector(show);"
                        "if(filter&&!filter.checked)filter.click();"
                        "const button=[...p.shadowRoot.querySelectorAll('[data-open-object]')]"
                        ".find(node=>node.dataset.openObject===asset.id);"
                        "if(!button)return {reason:'network link missing'};"
                        "button.click();"
                        "return {tab:p.tab,object:p.object};"
                    )
                    assert opened == {"tab": "devices", "object": owner["id"]}, (
                        entity_id,
                        owner,
                        opened,
                    )
                    card = await panel(
                        "const card=[...p.shadowRoot.querySelectorAll('[data-device-card]')]"
                        f".find(node=>node.dataset.deviceCard==={owner_id});"
                        "return {open:!!card?.open,groups:card?"
                        "[...card.querySelectorAll('.object-group')].map(node=>"
                        "JSON.parse(node.dataset.disclosure||'null')):[]};"
                    )
                    assert card["open"], (entity_id, owner, card)
                    sections = [
                        "measurements",
                        "outputs_operation",
                        "configuration",
                        "not_configured",
                        "relations",
                        "technical_information",
                    ]
                    groups = card["groups"]
                    assert all(
                        group
                        and len(group) == 3
                        and group[:2] == ["object-section", owner["id"]]
                        and group[2] in sections
                        for group in groups
                    ), (entity_id, owner, card)
                    keys = [group[2] for group in groups]
                    assert keys and keys[-1] == "technical_information", (
                        entity_id,
                        owner,
                        card,
                    )
                    assert keys == [key for key in sections if key in keys], (
                        entity_id,
                        owner,
                        card,
                    )
                    # Check the exact native entity in its own card, not an
                    # incidental duplicate elsewhere on the page.
                    assert await panel(
                        "const card=[...p.shadowRoot.querySelectorAll('[data-device-card]')]"
                        f".find(node=>node.dataset.deviceCard==={owner_id});"
                        "return !!card&&[...card.querySelectorAll('[data-inspect],[data-input]')]"
                        f".some(node=>node.dataset.inspect==={target}"
                        f"||node.dataset.input==={target});"
                    ), (entity_id, owner, card)

                if network_view:
                    assert await panel(
                        "const r=p.shadowRoot;"
                        "return !!r.querySelector('.network-columns')&&"
                        "!!r.querySelector('#show-inactive')&&"
                        "!r.querySelector('#show-inactive').checked&&"
                        "r.querySelector('#show-unresolved').checked&&"
                        "!r.querySelector('[data-input]')&&"
                        "!r.querySelector('header h1')&&"
                        "!['solar','heating','hot_water','outputs','energy'].some("
                        "tab=>r.querySelector('[data-tab='+tab+']'));"
                    ), "Network overview or page ownership contract is incorrect"
                if generic:
                    from homeassistant.helpers import entity_registry as er

                    assert history_sensor
                    recalibrate = er.async_get(hass).async_get_entity_id(
                        "button", "deltasol", f"{entry_id}_vbus_performance_test"
                    )
                    assert recalibrate
                    assert await panel(
                        "return p.tab==='overview' && "
                        "p.current().health.generic_controller && "
                        "!p.current().health.parameter_access && "
                        "!p.attentionItems().length && "
                        "!['solar','heating','hot_water','outputs','energy'].some("
                        "tab=>p.tabs().includes(tab)) && "
                        "JSON.stringify(p.rows().filter(row=>row.control)"
                        ".map(row=>row.entity_id))==="
                        + json.dumps(json.dumps([recalibrate] if user.is_admin else []))
                        + ";"
                    ), "Generic controller permits only authorized recalibration"
                elif not network_view:
                    assert await panel(
                        "return !!p.shadowRoot.querySelector('[data-tab=energy]');"
                    )
                    await panel(
                        "p.shadowRoot.querySelector('[data-tab=energy]').click();"
                        "return true;"
                    )
                    assert await panel(
                        "return p.tab==='energy' && "
                        "!!p.shadowRoot.querySelector('[data-inspect]') && "
                        "!p.shadowRoot.querySelector('[data-history],svg[role=img]');"
                    )
                if history_sensor:
                    if not generic:
                        from homeassistant.helpers import entity_registry as er

                        energy_sensor = er.async_get(hass).async_get_entity_id(
                            "sensor", "deltasol", f"isolated-gateway_{HQM_SENSOR_UID}"
                        )
                        assert energy_sensor
                        energy = json.dumps(energy_sensor)
                        energy_button = json.dumps(f'[data-inspect="{energy_sensor}"]')
                        if network_view:
                            await open_entity(energy_sensor, "energy")
                        assert await panel(
                            f"return p.row({energy})?.section==='energy' && "
                            f"p.row({energy})?.role==='power' && "
                            f"!!p.shadowRoot.querySelector({energy_button});"
                        ), "Native power entity missing from Energy"
                    target = json.dumps(history_sensor)
                    inspect_button = json.dumps(f'[data-inspect="{history_sensor}"]')
                    if network_view:
                        await open_entity(history_sensor, "overview")
                    else:
                        # Preserve the predecessor's separate energy/source journey.
                        if not generic:
                            assert await panel(
                                f"return p.row({target})?.section==='overview' && "
                                f"!p.shadowRoot.querySelector({inspect_button}) && "
                                "!!p.shadowRoot.querySelector('[data-all-sources]');"
                            )
                            await panel(
                                "p.shadowRoot.querySelector('[data-all-sources]').click();"
                                "return true;"
                            )
                        assert await panel("return p.tab==='overview';")
                        assert await panel(
                            "const asset=p.current().objects.find(a=>"
                            f"a.capabilities.some(row=>row.entity_id==={target}));"
                            "const input=p.shadowRoot.querySelector('#object');"
                            "if(!asset||![...input.options].some(o=>o.value===asset.id))"
                            "return false;"
                            "input.value=asset.id;"
                            "input.dispatchEvent(new Event('change',{bubbles:true}));"
                            "return p.object===asset.id;"
                        )
                    await ready(
                        f"return !!p?.shadowRoot.querySelector({inspect_button});"
                    )
                    assert await panel(
                        "return !p.shadowRoot.querySelector('[data-history],svg[role=img]');"
                    )
                    await panel(
                        f"const entity=p.shadowRoot.querySelector({inspect_button});"
                        "(entity.querySelector('[data-observation-value]')||entity).click();"
                        "return true;"
                    )
                    await ready(
                        "const dialog=find(document,'ha-more-info-dialog');"
                        f"return !!dialog?._open && dialog._entityId==={json.dumps(history_sensor)};"
                    )
                    if network_view:
                        # Both parts of the same native entity button must
                        # open HA's dialog, not a local dashboard inspector.
                        await close_native_more_info()
                        await panel(
                            f"p.shadowRoot.querySelector({inspect_button}).click();"
                            "return true;"
                        )
                        await ready(
                            "const dialog=find(document,'ha-more-info-dialog');"
                            f"return !!dialog?._open && dialog._entityId==={target};"
                        )
                    await close_native_more_info()
                    await panel(
                        (
                            "p.shadowRoot.querySelector('[data-tab=overview]').click();"
                            if network_view
                            else "const input=p.shadowRoot.querySelector('#object');"
                            "input.value='';"
                            "input.dispatchEvent(new Event('change',{bubbles:true}));"
                        )
                        + "return true;"
                    )
                    assert await panel("return p.object==='';")
                if user.is_admin:
                    assert await panel(
                        "return !!p.shadowRoot.querySelector('[data-tab=diagnostics]') && "
                        "!!p.shadowRoot.querySelector('[data-tab=engineering]');"
                    )
                    await panel(
                        "p.shadowRoot.querySelector('[data-tab=settings]').click();"
                        "return true;"
                    )
                    assert await panel(
                        "const root=p.shadowRoot,options=p.current().installation_configuration;"
                        "return !!options && typeof options.http_credentials==='boolean'"
                        "&& typeof options.vbus_credentials==='boolean'"
                        "&& root.textContent.includes(p.t('gateway_connection'))"
                        "&& root.textContent.includes(p.t('communication_preferences'))"
                        "&& root.textContent.includes(p.t('application_preferences'))"
                        "&&!root.querySelector('[data-input]')"
                        "&&!['local-test','http-test','test-auth'].some("
                        "secret=>JSON.stringify(options).includes(secret));"
                    )
                    await panel(
                        "p.shadowRoot.querySelector('[data-tab=diagnostics]').click();"
                        "return true;"
                    )
                    await ready(
                        "return p.tab==='diagnostics' && "
                        "p.rows().some(row=>row.role==='http_communication' && "
                        f"p.state(row)?.attributes?.desired_poll_interval_seconds==={minimum_http})"
                        " && !p.engineeringRequest;"
                    )
                    assert await panel(
                        "return !p.shadowRoot.querySelector('#inventory') && "
                        "!!p.shadowRoot.querySelector('[data-inspect]') && "
                        "p.shadowRoot.querySelector('[data-disclosure=advanced-protocol]')"
                        "?.open===false;"
                    )
                    await panel(
                        "p.shadowRoot.querySelector('[data-tab=engineering]').click();"
                        "return true;"
                    )
                    await ready(
                        "return p.tab==='engineering' && "
                        "!!p.shadowRoot.querySelector('[data-report-refresh]');"
                    )
                    assert await panel(
                        "return !p.engineeringRequest && "
                        "(!!p.report || !p.shadowRoot.querySelector('#inventory'));"
                    )
                    await panel(
                        "if(!p.report)p.shadowRoot.querySelector("
                        "'[data-report-refresh]').click();return true;"
                    )
                    await ready("return !!p?.report && p.tab==='engineering';")
                    assert await panel(
                        "const root=p.shadowRoot;return !!root.querySelector('#inventory')"
                        "&& ['discovery','functions','mapping'].every(key=>"
                        "root.querySelector('[data-engineering-'+key+']')?.open===false);"
                    )
                    if not generic:
                        # One representative native journey validates the
                        # shared interaction contract. Gateway-specific journeys
                        # above still exercise inspection and report access.
                        await focus_native_search()
                        interaction = await panel(
                            "const search=p.shadowRoot.querySelector('#technical-search');"
                            "search.value='Schema';"
                            "search.dispatchEvent(new Event('input',{bubbles:true}));"
                            "search.setSelectionRange(2,2);"
                            "const notice=p.notice;p.notice='Structural refresh';p.render();"
                            "const updated=p.shadowRoot.querySelector('#technical-search');"
                            "const result={value:updated.value,caret:updated.selectionStart,"
                            "focused:p.shadowRoot.activeElement===updated};"
                            "p.notice=notice;p.render();return result;"
                        )
                        assert interaction == {
                            "value": "Schema",
                            "caret": 2,
                            "focused": True,
                        }, f"Native interaction continuity: {interaction}"
                    assert await panel(
                        "return !p.shadowRoot.querySelector('[data-device-card]')"
                        "&&!p.shadowRoot.querySelector('[data-export]');"
                    )
                    # Export belongs to Diagnostics; the existing native report
                    # is requested only when the user explicitly exports it.
                    await panel(
                        "p.shadowRoot.querySelector('[data-tab=diagnostics]').click();"
                        "return true;"
                    )
                    await ready(
                        "return p.tab==='diagnostics' && "
                        "!!p.shadowRoot.querySelector('[data-export]');"
                    )
                    assert await panel(
                        "return (async()=>{const original=URL.createObjectURL;"
                        "const action=p.exportDiagnostics,decode=p.decodeEngineeringReport;"
                        "let exported,request,source;"
                        "URL.createObjectURL=blob=>{exported=blob.text();"
                        "return original.call(URL,blob);};"
                        "p.decodeEngineeringReport=async payload=>"
                        "(source=await decode.call(p,payload));"
                        "p.exportDiagnostics=()=>request=action.call(p);"
                        "try{p.shadowRoot.querySelector('[data-export]').click();"
                        "await request;if(!exported||!source)return false;"
                        "const data=await exported;"
                        "return JSON.stringify(JSON.parse(data))"
                        "===JSON.stringify(p.engineeringExport(source))"
                        "&&!['local-test','http-test','test-auth'].some("
                        "secret=>data.includes(secret));}"
                        "finally{URL.createObjectURL=original;"
                        "p.exportDiagnostics=action;p.decodeEngineeringReport=decode;}})();"
                    )
                else:
                    assert await panel(
                        "return !p.shadowRoot.querySelector('[data-tab=engineering]')"
                        " && !p.shadowRoot.querySelector('[data-tab=settings]')"
                        " && !p.shadowRoot.querySelector('[data-tab=diagnostics]');"
                    )
                if relay_output:
                    target = json.dumps(relay_output)
                    selector = json.dumps(f'[data-input="{relay_output}"]')
                    await open_entity(relay_output, "outputs")
                    await ready(f"return !!p?.row({target});")
                    relay_number = 1 if module_relay else 4
                    assert await panel(
                        f"const row=p.row({target});"
                        f"return row.role==='relay_mode' && row.output_number==={relay_number};"
                    )
                    if user.is_admin:
                        await ready(
                            f"return !!p?.shadowRoot.querySelector({selector});"
                        )
                        options = list(
                            hass.states.get(relay_output).attributes["options"]
                        )
                        expected = json.dumps(options)
                        assert await panel(
                            f"const input=p.shadowRoot.querySelector({selector});"
                            "return !input.disabled && "
                            "JSON.stringify([...input.options].map(o=>o.value))"
                            f"===JSON.stringify({expected});"
                        )
                        if exercise_relay:
                            entry = hass.config_entries.async_get_entry(entry_id)
                            relay = vbus_owner(entry.runtime_data)
                            telemetry = relay.telemetry
                            original_packets = (
                                Peer.packet_timestamp,
                                Peer.snapshot_timestamp,
                                Peer.all_packet_timestamps,
                                Peer.module_packet_timestamp,
                            )
                            mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
                            relay_key = "M1_R1" if module_relay else "R4"
                            peer_attribute = "em_mode" if module_relay else "mode"
                            sibling_attribute = "mode" if module_relay else "em_mode"
                            sibling_mode = getattr(Peer, sibling_attribute)
                            assert hass.states.get(relay_output).state == "Auto"
                            assert getattr(Peer, peer_attribute) == 2

                            apply = json.dumps(f'[data-apply="{relay_output}"]')
                            restore = json.dumps(f'[data-action="{relay_output}"]')
                            busy = (
                                "p?.shadowRoot?.querySelector('.notice')"
                                "?.textContent.includes('Working…')"
                            )
                            report_expression = (
                                "return p?.report ? {telemetry:p.report.telemetry,"
                                "parameter_access:p.report.parameter_access}:null;"
                            )
                            try:
                                Peer.all_packet_timestamps = True
                                Peer.packet_timestamp = int(time.time())
                                Peer.snapshot_timestamp = Peer.packet_timestamp
                                Peer.post_write_renewal = {
                                    "mutations": mutations,
                                    "waiting": False,
                                    "cached": 0,
                                    "renewed": 0,
                                    "hold": True,
                                }
                                await telemetry.async_refresh()
                                await ready(
                                    f"const input=p?.shadowRoot.querySelector({selector});"
                                    "return !!input&&!input.disabled&&input.value==='Auto';"
                                )
                                Peer.offer_waiting.clear()
                                Peer.offer_release.clear()
                                # Hold an actual peer offer before submitting
                                # the UI command. Whether the occupied grant
                                # is a routine read or the command itself, the
                                # user must still see pending, no mutation and
                                # a responsive independent Engineering view.
                                Peer.hold_next_offer = True
                                try:
                                    assert await panel(
                                        f"const input=p.shadowRoot.querySelector({selector});"
                                        "input.value='On';"
                                        f"p.shadowRoot.querySelector({apply}).click();"
                                        "return true;"
                                    )
                                    assert await asyncio.to_thread(
                                        Peer.offer_waiting.wait, 10
                                    ), "No held offer at independent peer"
                                    await ready(
                                        f"return !!({busy});",
                                        timeout=1,
                                    )
                                    Peer.snapshot_timestamp += 55
                                    if module_relay:
                                        # Independent direct EM1 presence stays
                                        # current while controller HTTP is held.
                                        # The native negative case separately
                                        # proves stale-only admission is denied.
                                        Peer.module_packet_timestamp = (
                                            Peer.snapshot_timestamp
                                        )
                                    await asyncio.wait_for(
                                        telemetry.async_refresh(), timeout=3
                                    )
                                    await panel(
                                        "p.shadowRoot.querySelector("
                                        "'[data-tab=engineering]').click();"
                                        "return true;"
                                    )
                                    await panel(
                                        "p.shadowRoot.querySelector("
                                        "'[data-report-refresh]').click();return true;"
                                    )
                                    await ready(
                                        "return !!p?.report && p.engineeringRequest?.complete;",
                                        timeout=7,
                                    )
                                    report = await panel(report_expression)
                                    assert await panel(f"return !!({busy});")
                                    assert report["telemetry"]["available"], report[
                                        "telemetry"
                                    ]
                                    assert (
                                        report["telemetry"]["stale_http_field_count"]
                                        > 0
                                    )
                                    binding = report["parameter_access"]["relays"][
                                        relay_key
                                    ]
                                    assert binding["command_identity_current"], binding
                                    native = hass.states.get(relay_output)
                                    assert native.attributes["command_identity_current"]
                                    assert native.state in ("Auto", "unknown"), native
                                    assert getattr(Peer, peer_attribute) == 2
                                    assert (
                                        Peer.writes,
                                        Peer.saves,
                                        Peer.bulk_saves,
                                    ) == mutations
                                finally:
                                    Peer.offer_release.set()
                                await ready(f"return !({busy});")
                                assert hass.states.get(relay_output).state == "On"
                                assert getattr(Peer, peer_attribute) == 4
                                assert Peer.writes == mutations[0] + 1
                                await open_entity(relay_output, "outputs")
                                await ready(
                                    f"const input=p?.shadowRoot.querySelector({selector});"
                                    f"const restore=p?.shadowRoot.querySelector({restore});"
                                    "return input?.value==='On'&&restore&&!restore.disabled;"
                                )
                                # The peer still withholds renewal. Stable
                                # target identity admits a second real command.
                                assert Peer.post_write_renewal["renewed"] == 0
                                Peer.snapshot_timestamp += 55
                                if module_relay:
                                    Peer.module_packet_timestamp = (
                                        Peer.snapshot_timestamp
                                    )
                                await telemetry.async_refresh()
                                packet_before = Peer.packet_timestamp
                                assert await panel(
                                    f"p.shadowRoot.querySelector({restore}).click();"
                                    "return true;"
                                )
                                await ready(
                                    f"const input=p?.shadowRoot.querySelector({selector});"
                                    f"return !({busy})&&input?.value==='Auto'&&!input.disabled;",
                                    timeout=30,
                                )
                                assert hass.states.get(relay_output).state == "Auto"
                                assert Peer.packet_timestamp == packet_before
                                assert getattr(Peer, peer_attribute) == 2
                                assert (
                                    Peer.writes,
                                    Peer.saves,
                                    Peer.bulk_saves,
                                ) == (mutations[0] + 2, mutations[1], mutations[2])
                                assert getattr(Peer, sibling_attribute) == sibling_mode
                                assert Peer.post_write_renewal["renewed"] == 0
                                Peer.module_packet_timestamp = None
                                Peer.post_write_renewal["hold"] = False
                                await await_post_write_renewal(relay, packet_before)
                                assert Peer.writes == mutations[0] + 2
                                print(
                                    "NATIVE_CONTRACT browser stale-cache "
                                    f"On-to-Auto and concurrent Engineering PASS {relay_key}",
                                    flush=True,
                                )
                            finally:
                                Peer.post_write_renewal = None
                                Peer.hold_next_offer = False
                                Peer.offer_release.set()
                                (
                                    Peer.packet_timestamp,
                                    Peer.snapshot_timestamp,
                                    Peer.all_packet_timestamps,
                                    Peer.module_packet_timestamp,
                                ) = original_packets
                                await telemetry.async_refresh()
                    else:
                        assert await panel(
                            f"return !p.row({target}).control && "
                            f"!p.shadowRoot.querySelector({selector});"
                        )
                if readonly_control:
                    await open_entity(readonly_control, "heating")
                    target = json.dumps(readonly_control)
                    selector = json.dumps(f'[data-input="{readonly_control}"]')
                    await ready(f"return !!p?.row({target});")
                    assert await panel(
                        f"return !p.row({target}).control && "
                        f"!p.shadowRoot.querySelector({selector});"
                    )
                if heating_mode:
                    selector = json.dumps(f'[data-input="{heating_mode}"]')
                    apply = json.dumps(f'[data-apply="{heating_mode}"]')
                    await open_entity(heating_mode, "heating")
                    await ready(f"return !!p?.shadowRoot.querySelector({selector});")
                    assert await panel(
                        f"const input=p.shadowRoot.querySelector({selector});"
                        "input.value='Day';"
                        f"p.shadowRoot.querySelector({apply}).click();return true;"
                    )
                    await ready(
                        "return !!p && !p.pending && "
                        f"p._hass.states[{json.dumps(heating_mode)}]?.state==='Day';"
                    )
                    assert hass.states.get(heating_mode).state == "Day"
                if numeric_control:
                    entity_id, values = numeric_control
                    selector = json.dumps(f'[data-input="{entity_id}"]')
                    apply = json.dumps(f'[data-apply="{entity_id}"]')
                    tab = "settings" if user.is_admin else "heating"
                    await open_entity(entity_id, tab)
                    await ready(f"return !!p?.shadowRoot.querySelector({selector});")
                    for value in values:
                        before_save = Peer.saves
                        assert await panel(
                            f"const input=p.shadowRoot.querySelector({selector});"
                            f"input.value={json.dumps(str(value))};"
                            "if(!input.checkValidity())return false;"
                            f"p.shadowRoot.querySelector({apply}).click();return true;"
                        )
                        await ready(
                            "return !!p && !p.pending && "
                            f"Number(p._hass.states[{json.dumps(entity_id)}]?.state)"
                            f"==={json.dumps(value)};"
                        )
                        assert float(hass.states.get(entity_id).state) == value
                        assert Peer.saves == before_save + 1
                        if numeric_peer_index is not None:
                            assert Peer.settings[numeric_peer_index] == round(
                                value * 10
                            )
                if schedule_control:
                    entity_id, starts = schedule_control
                    edit = json.dumps(f'[data-edit="{entity_id}"]')
                    await open_entity(entity_id, "settings")
                    for start in starts:
                        before_save = Peer.bulk_saves
                        await ready(f"return !!p?.shadowRoot.querySelector({edit});")
                        await panel(
                            f"p.shadowRoot.querySelector({edit}).click();return true;"
                        )
                        assert await panel(
                            "return !!p.editor && "
                            "p.shadowRoot.querySelector('[data-save]').disabled;"
                        )
                        await panel(
                            "const input=p.shadowRoot.querySelector("
                            '\'[data-window="0"][data-edge="0"]\');'
                            f"input.value={json.dumps(start)};"
                            "input.dispatchEvent(new Event('change',{bubbles:true}));"
                            "p.shadowRoot.querySelector('[data-preview]').click();"
                            "return true;"
                        )
                        await ready("return !!p && !p.pending && !!p.editor?.review;")
                        assert Peer.bulk_saves == before_save
                        assert await panel(
                            "return p.editor.review.references.length===2 && "
                            "!p.shadowRoot.querySelector('[data-save]').disabled;"
                        )
                        expected = f"{start}-10:00, 18:00-20:00"
                        await panel(
                            "p.shadowRoot.querySelector('[data-save]').click();"
                            "return true;"
                        )
                        await ready(
                            "return !!p && !p.pending && !p.editor && "
                            f"p._hass.states[{json.dumps(entity_id)}]?.state"
                            f"==={json.dumps(expected)};"
                        )
                        assert hass.states.get(entity_id).state == expected
                        assert Peer.bulk_saves == before_save + 1
            finally:
                # A failed browser journey remains failed. Profiling is
                # supplementary and must not mask its original assertion.
                try:
                    render_metrics = await evaluate(
                        "globalThis.resolRenderMetrics??null"
                    )
                    if render_metrics is not None:
                        print(
                            "NATIVE_BROWSER_RENDER_COST "
                            + json.dumps(
                                {
                                    "admin": user.is_admin,
                                    "generic": generic,
                                    "navigation_ready_seconds": initial_ready_seconds,
                                    **render_metrics,
                                }
                            ),
                            flush=True,
                        )
                except (AssertionError, ClientError, OSError, ValueError) as error:
                    print(
                        "NATIVE_BROWSER_RENDER_COST unavailable: "
                        + type(error).__name__,
                        flush=True,
                    )
                hass.auth.async_remove_refresh_token(refresh)
                await cdp(
                    "Page.removeScriptToEvaluateOnNewDocument",
                    identifier=script["identifier"],
                )
                await evaluate(
                    "if(location.protocol==='http:')localStorage.removeItem('hassTokens');true"
                )
                # Close this page, not another journey's shared target.
                async with session.get(
                    f"http://127.0.0.1:9222/json/close/{page['id']}"
                ) as response:
                    response.raise_for_status()


async def native_generic_controller(
    hass,
    primary,
    admin,
    product="KM2",
    *,
    browser_users=(),
    exercise_browser=False,
    exercise_automatic=False,
):
    """Exercise an unprofiled controller through an original gateway path."""
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.helpers import entity_registry as er

    from custom_components.deltasol.dashboard import dashboard_objects
    from custom_components.deltasol.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    registry = er.async_get(hass)
    Peer.secondary_unknown = True
    Peer.secondary_product = product
    Peer.secondary_timed = exercise_automatic
    dlx = product in ("DL2", "DL3")
    assert not exercise_automatic or dlx
    filtered_before = Peer.secondary_filtered_reads
    second = None
    try:
        flow = hass.config_entries.flow
        result = await flow.async_init(
            "deltasol",
            context={"source": "user"},
            data={"host": "127.0.0.1", "port": 18081},
        )
        if product != "DL2":
            assert result["step_id"] == "auth"
            result = await flow.async_configure(
                result["flow_id"], {"username": "admin", "password": "http-test"}
            )
        assert result["step_id"] == ("dl23options" if dlx else "options")
        data = {"scan_interval": 0 if exercise_automatic else 60}
        if dlx:
            data["api_key"] = "qualification & scope"
        result = await flow.async_configure(result["flow_id"], data)
        assert result["type"] == "create_entry"
        second = result["result"]
        await hass.async_block_till_done()
        if dlx:
            assert second.data["api_key"] == data["api_key"]
            assert Peer.secondary_filtered_reads > filtered_before
            filtered_before = Peer.secondary_filtered_reads
        uid = f"isolated-secondary_{GENERIC_SENSOR_UID}"
        sensor = registry.async_get_entity_id("sensor", "deltasol", uid)
        assert sensor and float(hass.states.get(sensor).state) == 42
        native_device = registry.async_get(sensor).device_id
        options = hass.config_entries.options
        result = await options.async_init(second.entry_id)
        preferences = {
            "vbus_password": "local-test",
            "enable_dashboard": True,
            "show_engineering": True,
        }
        if exercise_automatic:
            preferences["periodic_vbus_performance_test"] = False
        result = await options.async_configure(result["flow_id"], preferences)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        await await_parameter_start(second)
        measured = None
        if exercise_automatic:
            measured = await native_http_only_calibration(hass, second, registry)
        for reload in (False, True):
            if reload:
                assert await hass.config_entries.async_reload(second.entry_id)
                await await_parameter_start(second)
                await hass.async_block_till_done()
            assert second.state == ConfigEntryState.LOADED
            runtime = second.runtime_data
            relay = vbus_owner(runtime)
            if dlx:
                assert relay is None
                assert Peer.secondary_filtered_reads > filtered_before
                filtered_before = Peer.secondary_filtered_reads
                if exercise_automatic and reload:
                    # Revalidate the actual persisted profile on the new
                    # owner, not merely the existence of a retained report.
                    current = await await_http_profile(runtime.coordinator, measured)
                    assert current["context"] == measured["context"]
                    assert not runtime.coordinator.http_timing.periodic
            else:
                assert relay.last_update_success and relay.data.controller is None
                assert not relay.data.capabilities and not relay.data.configuration
            transport = runtime.coordinator.api.parameter_transport_health()
            assert transport["sessions"] == 0
            assert runtime.checkpoint_error is None
            assert registry.async_get_entity_id("sensor", "deltasol", uid) == sensor
            assert registry.async_get(sensor).device_id == native_device
            assert float(hass.states.get(sensor).state) == 42
            assert hass.states.get(sensor).attributes["capability_identity"] is None
            views = {view["id"]: view for view in dashboard_objects(hass, admin)}
            assert primary.entry_id in views
            generic = views[second.entry_id]
            assert generic["health"]["telemetry"]
            assert generic["health"]["generic_controller"]
            assert not generic["health"]["parameter_access"]
            assert not generic["health"]["checkpoint"]
            rows = [
                row for asset in generic["objects"] for row in asset["capabilities"]
            ]
            assert any(row["entity_id"] == sensor for row in rows)
            recalibrate = registry.async_get_entity_id(
                "button", "deltasol", f"{second.entry_id}_vbus_performance_test"
            )
            assert recalibrate
            assert {row["entity_id"] for row in rows if row["control"]} == {recalibrate}
            diagnostic = await async_get_config_entry_diagnostics(hass, second)
            assert diagnostic["parameter_access"]["status"] == (
                "unsupported_gateway" if dlx else "unsupported_or_ambiguous_controller"
            )
            button = registry.async_get_entity_id(
                "button", "deltasol", f"{second.entry_id}_configuration_discovery"
            )
            if dlx:
                assert button is None
            else:
                assert button and hass.states.get(button).state == "unavailable"
        if dlx:
            result = await flow.async_init(
                "deltasol",
                context={"source": "reconfigure", "entry_id": second.entry_id},
            )
            assert result["step_id"] == "user"
            result = await flow.async_configure(
                result["flow_id"], {"host": "127.0.0.1", "port": 18081}
            )
            if product == "DL3":
                assert result["step_id"] == "auth"
                result = await flow.async_configure(
                    result["flow_id"], {"username": "admin", "password": "http-test"}
                )
            assert result["step_id"] == "dl23options"
            filter_key = next(
                key for key in result["data_schema"].schema if key.schema == "api_key"
            )
            assert filter_key.default() == data["api_key"]
            result = await flow.async_configure(
                result["flow_id"], {"scan_interval": data["scan_interval"]}
            )
            assert (
                result["type"] == "abort"
                and result["reason"] == "reconfigure_successful"
            )
            await hass.async_block_till_done()
            await await_parameter_start(second)
            assert second.data["api_key"] == data["api_key"]
            assert Peer.secondary_filtered_reads > filtered_before
            assert registry.async_get_entity_id("sensor", "deltasol", uid) == sensor
            assert registry.async_get(sensor).device_id == native_device
        for user in browser_users:
            # Verify the post-reconfigure native projection independently
            # before testing the actual browser and its authenticated session.
            assert second.state == ConfigEntryState.LOADED
            views = {view["id"]: view for view in dashboard_objects(hass, user)}
            assert primary.entry_id in views and second.entry_id in views
            generic = views[second.entry_id]
            assert generic["health"]["telemetry"]
            assert generic["health"]["generic_controller"]
            assert any(
                row["entity_id"] == sensor
                for asset in generic["objects"]
                for row in asset["capabilities"]
            )
            print(
                f"NATIVE_CONTRACT generic projection {product} "
                f"admin={user.is_admin} PASS",
                flush=True,
            )
            assert generic["engineering"] == user.is_admin
            assert not generic["settings"] or user.is_admin
            assert {
                row["entity_id"]
                for asset in generic["objects"]
                for row in asset["capabilities"]
                if row["control"]
            } == ({recalibrate} if user.is_admin else set())
            if exercise_browser:
                await qualify_native_browser(
                    hass, user, second.entry_id, history_sensor=sensor, generic=True
                )
                print(
                    f"NATIVE_CONTRACT generic browser {product} admin={user.is_admin} PASS",
                    flush=True,
                )
        assert primary.state == ConfigEntryState.LOADED
        print(
            f"NATIVE_CONTRACT generic controller {product} coexistence PASS", flush=True
        )
    finally:
        if second is not None:
            assert await hass.config_entries.async_remove(second.entry_id)
        Peer.secondary_unknown = False
        Peer.secondary_product = "KM2"
        Peer.secondary_timed = False


def verify_http_profile(profile, minimum):
    """Check the same independent completed poll windows in every journey."""
    interval = profile["interval_seconds"]
    samples = profile["samples"][-2:]
    assert len(samples) == 2 and profile["route_count"] > 0, profile
    assert interval >= max(1, minimum), profile
    for sample in samples:
        assert sample["passed"] and sample["interval"] == interval, sample
        assert sample["renewed"] == sample["compared"] == profile["route_count"]
        assert 0.8 * interval <= sample["spacing"] <= 1.5 * interval, sample
        assert 0 <= sample["duration"] < 0.8 * interval, sample
        assert 0 <= sample["maximum_age"] <= interval, sample
    return interval


def verify_healthy_http_policy(telemetry, native, minimum):
    """Verify normal HTTP cadence without coupling it to VBus recovery."""
    assert native is not None, "Missing native HTTP communication state"
    attributes = native.attributes
    timing = telemetry.http_timing
    context, count, _ = telemetry.http_timing_evidence(telemetry.data or {})
    effective = telemetry.update_interval.total_seconds()
    expected = minimum or 5
    basis = "provisional"
    if timing.active and timing.context == context:
        expected = timing.candidate
        basis = "trial"
    elif timing.latest and timing.latest["context"] == context:
        expected = max(minimum, timing.latest["interval_seconds"])
        basis = "verified"
    evidence = {
        "minimum": minimum,
        "effective": effective,
        "expected": expected,
        "basis": basis,
        "status": timing.status,
        "recovery_reason": telemetry.http_recovery_reason,
        "last_result": timing.last_result,
        "samples": timing.samples,
        "native_state": native.state,
        "native": {
            key: attributes.get(key)
            for key in (
                "desired_poll_interval_seconds",
                "effective_poll_interval_seconds",
                "recovery_reason",
                "timing_status",
                "last_verified_at",
            )
        },
    }
    assert telemetry.last_update_success, evidence
    assert not telemetry.http_recovery_reason, evidence
    assert timing.minimum_interval == minimum, evidence
    assert native.state == "connected", evidence
    assert attributes["recovery_reason"] is None, evidence
    assert attributes["desired_poll_interval_seconds"] == minimum, evidence
    assert attributes["effective_poll_interval_seconds"] == effective, evidence
    assert attributes["timing_status"] == timing.status, evidence
    assert max(1, minimum) <= effective <= timing.search_limit, evidence
    assert effective == expected, evidence
    if basis == "trial":
        assert timing.status == "measuring" and timing.started and context, evidence
        assert count == timing.route_count and count > 0, evidence
    elif basis == "verified":
        profile = timing.latest
        assert profile["route_count"] == count and count > 0, evidence
        assert attributes["last_verified_at"] == profile["finished_at"], evidence
        verify_http_profile(profile, minimum)
    return evidence


async def await_post_write_renewal(relay, packet_before, *, require_current=False):
    """Observe actual independent peer and native renewal, not a poll count."""
    telemetry = relay.telemetry
    try:
        async with asyncio.timeout(10):
            while True:
                await telemetry.async_refresh()
                if (
                    Peer.post_write_renewal["renewed"] > 0
                    and Peer.packet_timestamp > packet_before
                    and relay.post_write_status["status"] == "renewed"
                ):
                    break
                await asyncio.sleep(0.1)
    except TimeoutError as error:
        raise AssertionError(
            "Independent HTTP renewal not established",
            {
                "post_write_status": relay.post_write_status,
                "peer_renewal": Peer.post_write_renewal,
                "peer_packet_before": packet_before,
                "peer_packet_after": Peer.packet_timestamp,
                "peer_snapshot": Peer.snapshot_timestamp,
                "peer_bus_owned": Peer.owner.locked(),
                "http_poll": telemetry.http_poll_evidence,
                "http_renewal": telemetry.http_statistics["renewal_evidence"],
                "stale_field_count": len(telemetry.stale_http_keys),
                "unobserved_module_field_count": len(telemetry.unobserved_module_keys),
            },
        ) from error
    await relay.async_refresh()
    assert relay.post_write_status["status"] == "renewed"
    if require_current and telemetry.stale_http_keys:
        # The independent VBus verification above can hold the peer long
        # enough to age the first HTTP packet. Require a second real HTTP
        # renewal after that read turn, rather than assessing the old packet.
        after_read = Peer.packet_timestamp
        try:
            async with asyncio.timeout(10):
                while True:
                    await telemetry.async_refresh()
                    if (
                        Peer.packet_timestamp > after_read
                        and not telemetry.stale_http_keys
                        and relay.post_write_status["status"] == "renewed"
                    ):
                        break
                    await asyncio.sleep(0.1)
        except TimeoutError as error:
            raise AssertionError(
                "Independent HTTP freshness after VBus verification not established",
                {
                    "peer_packet_before": after_read,
                    "peer_packet_after": Peer.packet_timestamp,
                    "stale_keys": sorted(telemetry.stale_http_keys),
                    "post_write_status": relay.post_write_status,
                },
            ) from error


async def await_http_profile(telemetry, previous=None):
    """Observe actual completed HTTP windows, not injected policy state."""
    timing = telemetry.http_timing
    try:
        async with asyncio.timeout(90):
            while (
                not timing.latest
                or timing.active
                or timing.requested
                or (
                    previous and timing.latest["finished_at"] == previous["finished_at"]
                )
            ):
                await asyncio.sleep(0.1)
    except TimeoutError as error:
        raise AssertionError(
            "HTTP automatic profile not verified",
            {
                "status": timing.status,
                "last_result": timing.last_result,
                "current": timing.latest,
                "polls": telemetry.http_statistics,
                "peer_http": dict(Peer.paced_http),
                "peer_renewal_gap": Peer.paced_renewal_gap,
            },
        ) from error
    profile = timing.latest
    interval = verify_http_profile(profile, timing.minimum_interval)
    assert telemetry.update_interval.total_seconds() == interval
    return profile


async def native_http_only_calibration(hass, entry, registry):
    """The native recalibration action also works with no parameter owner."""
    runtime = entry.runtime_data
    telemetry = runtime.coordinator
    assert vbus_owner(runtime) is None
    assert telemetry.http_timing.minimum_interval == 0
    assert not telemetry.http_timing.periodic
    before = (Peer.writes, Peer.saves, Peer.bulk_saves)
    first = await await_http_profile(telemetry)
    assert telemetry.http_timing.next_due() is None
    button = registry.async_get_entity_id(
        "button", "deltasol", f"{entry.entry_id}_vbus_performance_test"
    )
    sensor = registry.async_get_entity_id(
        "sensor", "deltasol", f"{entry.entry_id}_http_communication"
    )
    assert button and sensor
    await hass.services.async_call(
        "button", "press", {"entity_id": button}, blocking=True
    )
    measured = await await_http_profile(telemetry, first)
    attrs = hass.states.get(sensor).attributes
    assert attrs["desired_poll_interval_seconds"] == 0
    assert attrs["effective_poll_interval_seconds"] == measured["interval_seconds"]
    assert attrs["last_verified_at"] == measured["finished_at"]
    assert telemetry.http_timing.next_due() is None
    assert (telemetry.api.parameter_transport_health() or {}).get("sessions", 0) == 0
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == before
    print(
        "NATIVE_CONTRACT HTTP-only automatic/manual profile "
        + json.dumps(measured, sort_keys=True),
        flush=True,
    )
    return measured


async def persisted_generic_lifecycle(
    hass, directory, phase, phase_started, *, create=False
):
    """Preserve real imported entries, native names and Recorder across boots."""
    from datetime import UTC, datetime, timedelta

    from aiohttp import ClientSession
    from homeassistant.auth.const import GROUP_ID_ADMIN
    from homeassistant.components.recorder import get_instance
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    flow = hass.config_entries.flow
    checkpoint = directory / "qualification-generic-identities.json"
    previous = {} if create else json.loads(checkpoint.read_text(encoding="utf-8"))
    identities = {}
    entries = []
    for port, product in GENERIC_GATEWAYS.items():
        dlx = product in ("DL2", "DL3")
        if create:
            # Import an existing upstream-compatible filter, without inventing
            # support in the predecessor's older interactive config flow.
            result = await flow.async_init(
                "deltasol",
                context={"source": "import"},
                data={
                    "host": f"127.0.0.1:{port}",
                    "username": "" if product == "DL2" else "admin",
                    "password": "" if product == "DL2" else "http-test",
                    "scan_interval": 60,
                    "api_key": "qualification-scope" if dlx else "",
                },
            )
            assert result["type"] == "create_entry", result["type"]
            entry = result["result"]
            await hass.async_block_till_done()
            assert not entry.options, "Startup must not persist implicit options"
            result = await hass.config_entries.options.async_init(entry.entry_id)
            result = await hass.config_entries.options.async_configure(
                result["flow_id"],
                {
                    "vbus_password": "local-test" if not dlx else "",
                    "enable_dashboard": False,
                    "show_engineering": False,
                },
            )
            assert result["type"] == "create_entry"
            await hass.async_block_till_done()
        else:
            (entry,) = [
                item
                for item in hass.config_entries.async_entries("deltasol")
                if int(item.data["port"]) == port
            ]
        entries.append(entry)
        await await_parameter_start(entry)
        assert entry.state == ConfigEntryState.LOADED
        uid = f"isolated-generic-{port}_{GENERIC_SENSOR_UID}"
        sensor = registry.async_get_entity_id("sensor", "deltasol", uid)
        assert sensor and float(hass.states.get(sensor).state) == 42
        row = registry.async_get(sensor)
        device = devices.async_get(row.device_id)
        if create:
            registry.async_update_entity(sensor, name=f"Owner {product} temperature")
            devices.async_update_device(device.id, name_by_user=f"Owner {product}")
            row = registry.async_get(sensor)
            device = devices.async_get(row.device_id)
        assert row.name == f"Owner {product} temperature"
        assert device.name_by_user == f"Owner {product}"
        assert row.config_entry_id == entry.entry_id
        runtime = entry.runtime_data
        transport = runtime.coordinator.api.parameter_transport_health()
        assert transport is None or transport["sessions"] == 0
        relay = vbus_owner(runtime)
        assert relay is None or (
            relay.data and not relay.data.capabilities and not relay.data.configuration
        )
        if dlx:
            assert entry.data["api_key"] == "qualification-scope"
            assert Peer.generic_filtered_reads[port] > 0
        identities[str(port)] = {
            "entry": entry.entry_id,
            "unique_id": row.unique_id,
            "sensor": sensor,
            "device": device.id,
            "data": dict(entry.data),
            "options": dict(entry.options),
        }
    if create:
        checkpoint.write_text(json.dumps(identities), encoding="utf-8")
    else:
        # Report only changed field names, never saved credential values.
        assert identities == previous, {
            port: sorted(
                key
                for key in identities.get(port, {}).keys()
                | previous.get(port, {}).keys()
                if identities.get(port, {}).get(key) != previous.get(port, {}).get(key)
            )
            for port in identities.keys() | previous.keys()
            if identities.get(port) != previous.get(port)
        }
    await hass.async_block_till_done()
    await get_instance(hass).async_block_till_done()
    # Read actual native history, not the integration's observation checkpoint.
    origin = qualification_origin(hass)
    user = await hass.auth.async_create_user(
        "Generic lifecycle verifier", group_ids=[GROUP_ID_ADMIN]
    )
    token = await hass.auth.async_create_refresh_token(user, client_id=origin + "/")
    try:
        async with (
            ClientSession() as session,
            session.ws_connect(origin + "/api/websocket") as ws,
        ):
            assert (await ws.receive_json())["type"] == "auth_required"
            await ws.send_json(
                {
                    "type": "auth",
                    "access_token": hass.auth.async_create_access_token(token),
                }
            )
            assert (await ws.receive_json())["type"] == "auth_ok"
            now = datetime.now(UTC)
            await ws.send_json(
                {
                    "id": 1,
                    "type": "history/history_during_period",
                    "entity_ids": [item["sensor"] for item in identities.values()],
                    "start_time": (now - timedelta(days=1)).isoformat(),
                    "end_time": now.isoformat(),
                    "include_start_time_state": False,
                    "minimal_response": False,
                    "no_attributes": False,
                    "significant_changes_only": False,
                }
            )
            response = await ws.receive_json(timeout=15)
            assert response["success"]
            for item in identities.values():
                assert any(
                    row["s"] in ("42", "42.0")
                    and (
                        create
                        or row.get("lu", row.get("lc", phase_started)) < phase_started
                    )
                    for row in response["result"][item["sensor"]]
                ), f"Generic native history missing after {phase}"
    finally:
        hass.auth.async_remove_refresh_token(token)
    print(f"NATIVE_CONTRACT persisted four generic gateways {phase} PASS", flush=True)
    return entries


UPGRADE_MATRIX_CONTINUATIONS = (
    "upgrade-native-topology",
    "upgrade-native-configuration",
    "upgrade-native-operating",
    "upgrade-native-weekly",
)


UPGRADE_CONTINUATIONS = (
    "upgrade-native",
    *UPGRADE_MATRIX_CONTINUATIONS,
    "upgrade-recovery",
    "upgrade-connection",
    "upgrade-fallback",
    "upgrade-passive",
    "upgrade-priority-local",
    "upgrade-priority-module",
)


async def qualify(directory, phase):
    from homeassistant import bootstrap, loader
    from homeassistant.config_entries import ConfigEntry, ConfigEntryState
    from homeassistant.core import Context, HomeAssistant
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import entity_registry as er

    phase_started = time.time()
    last_checkpoint = time.monotonic()

    def phase_checkpoint(label):
        nonlocal last_checkpoint
        now = time.monotonic()
        print(
            f"ISOLATED_HA {phase} {label}: step={now - last_checkpoint:.1f}s "
            f"total={time.time() - phase_started:.1f}s "
            f"sessions={Peer.sessions} reads={Peer.reads} lookups={Peer.lookups}",
            flush=True,
        )
        last_checkpoint = now

    async def observed(label, operation):
        """Bound short isolated scenarios, not product communication timeouts."""
        phase_checkpoint(f"{label} start")
        loop = asyncio.get_running_loop()
        heartbeat = None

        def progress():
            nonlocal heartbeat
            phase_checkpoint(f"{label} still running")
            for task in asyncio.all_tasks():
                frames = task.get_stack(limit=1)
                if frames:
                    frame = frames[0]
                    print(
                        f"  pending {frame.f_code.co_name}:{frame.f_lineno}",
                        flush=True,
                    )
            heartbeat = loop.call_later(20, progress)

        heartbeat = loop.call_later(20, progress)
        try:
            async with asyncio.timeout(120):
                return await operation
        finally:
            heartbeat.cancel()
            phase_checkpoint(f"{label} end")

    async def reload_entry():
        phase_checkpoint("reload start")
        try:
            return await hass.config_entries.async_reload(entry.entry_id)
        finally:
            phase_checkpoint(f"reload end ({entry.state}, reason={entry.reason})")

    hass = HomeAssistant(str(directory))
    loader.async_setup(hass)
    hass.config.skip_pip = True
    config = {
        "homeassistant": {
            "name": "Isolated DeltaSol qualification",
            "latitude": 0,
            "longitude": 0,
            "elevation": 0,
            "unit_system": "metric",
            "time_zone": "UTC",
        },
        "deltasol": {},
        "frontend": {},
        "recorder": {},
        "history": {},
    }
    # HA 2026.11 migrates HTTP YAML once as a pending five-minute trial.
    # Readiness confirms it on baseline only; later boots require stable storage.
    if phase == "baseline":
        config["http"] = {"server_host": "127.0.0.1", "server_port": 18123}
    if phase in ("upgrade", "restart"):
        # The baseline fixture already represents a commissioned installation.
        # Complete only the isolated HA onboarding metadata, not product state.
        from homeassistant.components.onboarding.const import STEPS
        from homeassistant.helpers.storage import Store

        await Store(hass, 4, "onboarding", private=True).async_save(
            {"done": list(STEPS)}
        )
    # Load the installed candidate's own catalogue types from the actual
    # isolated HA config directory, before entry setup can start Discovery.
    sys.path.insert(0, str(directory))
    from custom_components.deltasol.catalog import Catalog, CatalogError, Definition
    from custom_components.deltasol.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    # Restrict only the independent peer's long discovery workload. The
    # candidate still loads the complete, checksum-verified vendor archive
    # and binds all runtime contracts against its original definitions.
    # The separate 3,200-item soak and exact-archive source test retain
    # large-inventory coverage. This is not a full physical catalogue scan.
    qualification_names = qualification_fixture_names()

    def assert_weekly_evidence(diagnostic):
        weekly = diagnostic["configuration_discovery"]["weekly_programs"]
        assert weekly["write_access"] == "not_verified"
        week = weekly["programs"]["Wsu1"]
        assert week["allocated"] and week["initialized"]
        monday = week["days"]["Mo"]
        assert monday["observed_words"] == Peer.weekly_words[18419]
        assert monday["candidate_status"] == "wire_word_mapping_verified"
        assert monday["payload_verified"]
        expected_start = 480 if Peer.weekly_words[18419][0] == 0x50482820 else 510
        assert monday["candidate_windows"] == [
            {"start_minute": expected_start, "end_minute": 600},
            {"start_minute": 1080, "end_minute": 1200},
        ]
        tuesday = week["days"]["Di"]
        assert tuesday["observed_words"] == [-48326, -1, None]
        assert "candidate_windows" not in tuesday
        assert not tuesday["payload_verified"]
        assert (
            weekly["references"]["Anlage_Wf1_SchaltuhrNr"]["candidate_program"]
            == "Wsu1"
        )

    candidate_filter = (
        qualification_capture_filter()
        if phase in ("upgrade", "restart", *UPGRADE_CONTINUATIONS)
        else nullcontext()
    )
    candidate_filter.__enter__()
    semantic_pacing = ExitStack()

    def accelerate_semantics():
        # Only successful idle pacing changes; real TCP and all transport
        # fault deadlines, retry backoff and safety checks remain active.
        semantic_pacing.enter_context(
            patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 0.05)
        )
        semantic_pacing.enter_context(
            patch("custom_components.deltasol.DISCOVERY_BATCH_GAP_SECONDS", 0.02)
        )

    fixture = small_capture_catalog()
    if phase in ("upgrade", "upgrade-native"):
        initial_catalog = patch(
            "custom_components.deltasol.load_catalog", return_value=fixture
        )
    elif phase == "restart":
        # A temporarily unusable catalogue must not overwrite the checkpoint.
        # The existing reload test below then restores the verified fixture.
        initial_catalog = patch(
            "custom_components.deltasol.load_catalog",
            side_effect=CatalogError("Qualification catalogue unavailable"),
        )
    else:
        initial_catalog = nullcontext()
    stopped = False

    async def dashboard_request(user, command, **payload):
        return await native_dashboard_request(hass, user, command, **payload)

    matrix_start = time.monotonic()
    cpu_start = time.process_time()

    def matrix_checkpoint(label):
        health = entry.runtime_data.coordinator.api.parameter_transport_health()
        phases = health["phase_timings"]
        session_total = phases["session"]["total_seconds"]
        cooldown_total = phases["cooldown_wait"]["total_seconds"]
        print(
            f"ISOLATED_HA matrix {label}: "
            f"{time.monotonic() - matrix_start:.1f}s "
            f"cpu={time.process_time() - cpu_start:.1f}s "
            f"session_total={session_total:.1f}s cooldown_total={cooldown_total:.1f}s "
            f"sessions={Peer.sessions} reads={Peer.reads} "
            f"lookups={Peer.lookups} writes={Peer.writes} saves={Peer.saves}",
            flush=True,
        )

    def matrix_entity(name, kind):
        return registry.async_get_entity_id(
            kind, "deltasol", f"isolated-gateway_7112_{name}_configuration"
        )

    async def matrix_observed_state(target, expected=None):
        """Wait only for an external controller change to be observed."""
        assert target, expected
        try:
            async with asyncio.timeout(30):
                while True:
                    state = hass.states.get(target)
                    if state and state.state not in ("unknown", "unavailable"):
                        if expected is None or state.state == str(expected):
                            return state.state
                        if (
                            isinstance(expected, (int, float))
                            and float(state.state) == expected
                        ):
                            return state.state
                    await asyncio.sleep(0.1)
        except TimeoutError as error:
            raise AssertionError(
                f"Native observation {target}: expected {expected}, "
                f"actual {hass.states.get(target)}"
            ) from error

    async def matrix_native_action(
        domain, service, data, *, blocking, context=None, unavailable=False
    ):
        """Dispatch once; a successful service must finish its own reads."""
        target = data["entity_id"]
        assert target, (domain, service, data)
        if not unavailable:
            assert hass.states.get(target).state != "unavailable", target
        await hass.services.async_call(
            domain, service, data, blocking=blocking, context=context
        )

    async def matrix_set_mode(entity_id, option):
        await matrix_native_action(
            "select",
            "select_option",
            {"entity_id": entity_id, "option": option},
            blocking=True,
        )

    async def matrix_number(name, value):
        target = matrix_entity(name, "number")
        assert target, name
        await matrix_native_action(
            "number",
            "set_value",
            {"entity_id": target, "value": value},
            blocking=True,
        )
        assert float(hass.states.get(target).state) == value

    async def matrix_archive():
        # Discover the actual installed-function selectors through TCP, not
        # direct runtime injection. Then operate native Number/Select/Switch
        # entities and check both wire persistence and HA observations.
        archive = directory / "deltasol" / "BXPLUS_2.08.zip"
        archive.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile("/reference/BXPLUS_2.08.zip", archive)
        # Reproduce the field regression with the existing private checkpoint
        # from the earlier fixture, whose catalogue identity is incompatible
        # with the actual verified archive. Reload through native HA.
        before = (Peer.writes, Peer.saves)
        assert await reload_entry()
        await await_parameter_start(entry)
        runtime = entry.runtime_data
        assert runtime.capture is None
        assert runtime.checkpoint_error == "checkpoint_incompatible"
        assert runtime.rejected_capture is not None
        assert vbus_owner(runtime)._configuration_catalog().matches(ADDRESS, CHANGESET)
        await independent_inventory_recovery(hass, entry)
        assert runtime.capture is None
        assert (Peer.writes, Peer.saves) == before
        print("ISOLATED_HA independent live capability recovery PASS", flush=True)
        from homeassistant.auth.const import (
            GROUP_ID_ADMIN,
            GROUP_ID_READ_ONLY,
            GROUP_ID_USER,
        )
        from homeassistant.components.frontend import DATA_PANELS

        from custom_components.deltasol.dashboard import (
            dashboard_objects,
            scoped_control,
        )

        admin = await hass.auth.async_create_user(
            "Qualification administrator", group_ids=[GROUP_ID_ADMIN]
        )
        resident = await hass.auth.async_create_user(
            "Qualification resident", group_ids=[GROUP_ID_USER]
        )
        readonly = await hass.auth.async_create_user(
            "Qualification reader", group_ids=[GROUP_ID_READ_ONLY]
        )
        assert not resident.is_admin and not readonly.is_admin
        assert not dashboard_objects(hass, admin)
        assert "resol" not in hass.data.get(DATA_PANELS, {})
        options = hass.config_entries.options
        result = await options.async_init(entry.entry_id)
        result = await options.async_configure(
            result["flow_id"],
            {
                "vbus_password": "local-test",
                "keep_connected": False,
                "enable_dashboard": True,
                "show_engineering": True,
            },
        )
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        await await_parameter_start(entry)
        assert entry.state == ConfigEntryState.LOADED
        assert "resol" in hass.data[DATA_PANELS]
        (admin_view,) = dashboard_objects(hass, admin)
        (resident_view,) = dashboard_objects(hass, resident)
        (reader_view,) = dashboard_objects(hass, readonly)
        assert admin_view["engineering"] and admin_view["settings"]
        # Every readable, enabled native entity in this installed fixture must
        # occur exactly once in the administrator's scoped projection.
        from homeassistant.helpers import device_registry as dashboard_devices

        devices = dashboard_devices.async_get(hass)
        expected_entities = {
            row.entity_id
            for row in registry.entities.values()
            if row.config_entry_id == entry.entry_id
            and row.platform == "deltasol"
            and row.disabled_by is None
            and row.hidden_by is None
            and row.device_id
            and (device := devices.async_get(row.device_id))
            and device.config_entry_id == entry.entry_id
            and any(domain == "deltasol" for domain, _ in device.identifiers)
        }
        projected_entities = [
            row["entity_id"]
            for asset in admin_view["objects"]
            for row in asset["capabilities"]
        ]
        assert len(projected_entities) == len(set(projected_entities))
        assert set(projected_entities) == expected_entities
        # The previous artifact retains its old projection contract. The
        # candidate additionally proves real registry identity and rename ACL.
        if any("network_status" in asset for asset in admin_view["objects"]):
            physical = next(
                asset
                for asset in admin_view["objects"]
                if any(row["entity_id"] == select for row in asset["capabilities"])
            )
            assert physical["category"] == "physical"
            linked = [
                asset
                for asset in admin_view["objects"]
                if asset["category"] == "logical"
                and asset["physical_owner"] == physical["id"]
            ]
            assert linked, "No native logical owner resolved to the controller"
            assert all(
                not asset["rename_allowed"] for asset in resident_view["objects"]
            )
            assert all(not asset["rename_allowed"] for asset in reader_view["objects"])
            old_name = devices.async_get(physical["id"]).name_by_user
            denied = await dashboard_request(
                resident,
                "config/device_registry/update",
                device_id=physical["id"],
                name_by_user="Denied qualification rename",
            )
            assert not denied["success"]
            assert devices.async_get(physical["id"]).name_by_user == old_name
            try:
                renamed = await dashboard_request(
                    admin,
                    "config/device_registry/update",
                    device_id=physical["id"],
                    name_by_user="Qualification controller alias",
                )
                assert renamed["success"]
                view = dashboard_objects(hass, admin)[0]
                by_id = {asset["id"]: asset for asset in view["objects"]}
                assert by_id[physical["id"]]["name"] == "Qualification controller alias"
                assert all(
                    by_id[asset["id"]]["physical_owner"] == physical["id"]
                    for asset in linked
                )
                assert {
                    row["entity_id"]
                    for asset in by_id.values()
                    for row in asset["capabilities"]
                } == expected_entities
            finally:
                restored = await dashboard_request(
                    admin,
                    "config/device_registry/update",
                    device_id=physical["id"],
                    name_by_user=old_name,
                )
                assert restored["success"]
            print(
                "NATIVE_CONTRACT network owner and registry rename ACL PASS",
                flush=True,
            )
        admin_sensor = next(
            row
            for asset in admin_view["objects"]
            for row in asset["capabilities"]
            if row["entity_id"] == sensor
        )
        assert admin_sensor["telemetry_packet"] == SENSOR_UID.split("__")[0]
        assert admin_sensor["telemetry_field"] == SENSOR_UID.split("__")[1]
        assert all(
            "telemetry_packet" not in row
            for asset in resident_view["objects"]
            for row in asset["capabilities"]
        )
        assert not resident_view["engineering"] and not resident_view["settings"]
        assert not reader_view["engineering"]
        assert all(
            not row["control"]
            for asset in reader_view["objects"]
            for row in asset["capabilities"]
        )
        assert any(
            row["entity_id"] == sensor
            for asset in resident_view["objects"]
            for row in asset["capabilities"]
        )
        assert scoped_control(hass, admin, entry.entry_id, select)["control"]
        second = ConfigEntry(
            version=entry.version,
            minor_version=entry.minor_version,
            domain="deltasol",
            title="Second installation",
            data={**entry.data, "port": 18081},
            source="user",
            unique_id="isolated-secondary",
            options={"enable_dashboard": True, "show_engineering": False},
            discovery_keys=MappingProxyType({}),
            subentries_data=None,
        )
        await hass.config_entries.async_add(second)
        await hass.async_block_till_done()
        assert second.state == ConfigEntryState.LOADED
        second_sensor = registry.async_get_entity_id(
            "sensor", "deltasol", f"isolated-secondary_{SENSOR_UID}"
        )
        assert second_sensor and second_sensor != sensor
        assert registry.async_get(second_sensor).config_entry_id == second.entry_id
        assert float(hass.states.get(second_sensor).state) == 42
        views = {view["id"]: view for view in dashboard_objects(hass, admin)}
        assert set(views) == {entry.entry_id, second.entry_id}
        assert views[entry.entry_id]["engineering"]
        assert not views[second.entry_id]["engineering"]
        assert "resol" in hass.data[DATA_PANELS]
        assert await hass.config_entries.async_remove(second.entry_id)
        assert "resol" in hass.data[DATA_PANELS]
        assert len(dashboard_objects(hass, admin)) == 1
        assert registry.async_get(sensor).config_entry_id == entry.entry_id
        for product in ("KM2", "DL2Plus", "DL2", "DL3"):
            await native_generic_controller(
                hass,
                entry,
                admin,
                product,
                browser_users=(admin, resident),
                exercise_browser=product == "KM2",
                exercise_automatic=product == "DL3",
            )
        for user, ident in ((resident, entry.entry_id), (admin, "other-entry")):
            try:
                scoped_control(hass, user, ident, select)
            except HomeAssistantError:
                pass
            else:
                raise AssertionError("Engineering or foreign entry control leaked")
        from aiohttp import ClientSession

        # Concurrent real clients exercise native permissions and reconnect
        # while normal parameter inventory and HTTP continue independently.
        # Count decoded event JSON, not framed/compressed network bytes.
        tokens = [
            await hass.auth.async_create_refresh_token(
                user, client_id=qualification_origin(hass) + "/"
            )
            for user in (resident, admin)
        ]
        metrics = {}
        from custom_components.deltasol import dashboard as dashboard_module

        projection_times = []
        original_projection = dashboard_module.dashboard_objects

        def measured_projection(*args, **kwargs):
            started = time.perf_counter()
            try:
                return original_projection(*args, **kwargs)
            finally:
                projection_times.append(time.perf_counter() - started)

        # Exact candidate: compare the subscription's reused projection with
        # the canonical full native view synchronously on the first real
        # changed observation per role. This is developer parity evidence,
        # not a predecessor timing result; track the extra parity cost.
        observation_update = getattr(
            dashboard_module, "dashboard_observation_update", None
        )
        observation_metrics = {
            "unchanged_reuse": 0,
            "changed_reuse": 0,
            "fallback": 0,
            "parity_seconds": {},
            "parity_roles": [],
        }

        def measured_observation_update(installation, before, after):
            updated = observation_update(installation, before, after)
            if updated is None:
                observation_metrics["fallback"] += 1
            elif updated is installation:
                observation_metrics["unchanged_reuse"] += 1
            else:
                observation_metrics["changed_reuse"] += 1
                label = "admin" if installation["settings"] else "resident"
                if label not in observation_metrics["parity_roles"]:
                    account = admin if installation["settings"] else resident
                    started = time.perf_counter()
                    expected = original_projection(hass, account, installation["id"])
                    observation_metrics["parity_seconds"][label] = (
                        time.perf_counter() - started
                    )
                    assert expected == [updated], (
                        label,
                        "native projection differs from full",
                    )
                    observation_metrics["parity_roles"].append(label)
            return updated

        async def receive_event(ws, label):
            message = await ws.receive_json()
            if message.get("type") == "event":
                stats = metrics[label]
                stats["events"] += 1
                stats["event_json_bytes"] += len(json.dumps(message).encode())
            return message

        projections = {}

        def receive_projection(label, update):
            if isinstance(update, list):
                projections[label] = update
                return update
            metrics[label]["patch_events"] += 1
            projection = projections[label]
            for change in update["patch"]:
                installation = next(
                    row for row in projection if row["id"] == change["id"]
                )
                installation.update(change["fields"])
                for asset in change["objects"]:
                    objects = installation["objects"]
                    index = next(
                        i for i, row in enumerate(objects) if row["id"] == asset["id"]
                    )
                    objects[index] = asset
                for replacement in change["rows"]:
                    asset = next(
                        row
                        for row in installation["objects"]
                        if row["id"] == replacement["id"]
                    )
                    for row in replacement["capabilities"]:
                        rows = asset["capabilities"]
                        index = next(
                            i
                            for i, old in enumerate(rows)
                            if old["entity_id"] == row["entity_id"]
                        )
                        rows[index] = row
            return projection

        async def subscribe(ws, token, label, *, is_admin):
            metrics[label] = {
                "events": 0,
                "event_json_bytes": 0,
                "latencies": [],
                "patch_events": 0,
            }
            async with asyncio.timeout(10):
                assert (await ws.receive_json())["type"] == "auth_required"
                await ws.send_json(
                    {
                        "type": "auth",
                        "access_token": hass.auth.async_create_access_token(token),
                    }
                )
                assert (await ws.receive_json())["type"] == "auth_ok"
                await ws.send_json(
                    {"id": 1, "type": "deltasol/dashboard/subscribe", "delta": True}
                )
                assert (await ws.receive_json())["success"]
                initial = receive_projection(
                    label, (await receive_event(ws, label))["event"]
                )[0]
                assert initial["engineering"] == is_admin
                assert initial["settings"] == is_admin
                assert initial["health"]["parameter_current"]
                if not is_admin:
                    assert all(
                        "telemetry_packet" not in row
                        for asset in initial["objects"]
                        for row in asset["capabilities"]
                    )

        async def observe_temperature(ws, label, value, started):
            async with asyncio.timeout(10):
                while True:
                    message = await receive_event(ws, label)
                    if message.get("type") != "event":
                        continue
                    for installation in receive_projection(label, message["event"]):
                        for asset in installation["objects"]:
                            for row in asset["capabilities"]:
                                if (
                                    row["entity_id"] == sensor
                                    and row["last_observed_value"] == value
                                ):
                                    metrics[label]["latencies"].append(
                                        time.monotonic() - started
                                    )
                                    return

        endpoint = qualification_origin(hass) + "/api/websocket"
        temperature = Peer.temperature
        counters = (Peer.writes, Peer.saves, Peer.bulk_saves)
        coordinator = entry.runtime_data.coordinator
        projection_measurement = patch.object(
            dashboard_module, "dashboard_objects", measured_projection
        )
        projection_measurement.start()
        observation_measurement = (
            patch.object(
                dashboard_module,
                "dashboard_observation_update",
                measured_observation_update,
            )
            if observation_update
            else None
        )
        if observation_measurement:
            observation_measurement.start()
        try:
            async with (
                ClientSession() as session,
                session.ws_connect(endpoint) as resident_ws,
                session.ws_connect(endpoint) as admin_ws,
            ):
                await asyncio.gather(
                    subscribe(resident_ws, tokens[0], "resident", is_admin=False),
                    subscribe(admin_ws, tokens[1], "admin", is_admin=True),
                )
                started = time.monotonic()
                Peer.temperature = (43.0, "°C")
                await coordinator.async_refresh()
                assert float(hass.states.get(sensor).state) == 43
                await asyncio.gather(
                    observe_temperature(resident_ws, "resident", 43, started),
                    observe_temperature(admin_ws, "admin", 43, started),
                )
                await resident_ws.close()
                async with session.ws_connect(endpoint) as replacement:
                    await subscribe(
                        replacement, tokens[0], "resident_reconnect", is_admin=False
                    )
                    started = time.monotonic()
                    Peer.temperature = temperature
                    await coordinator.async_refresh()
                    await asyncio.gather(
                        observe_temperature(
                            replacement, "resident_reconnect", 42, started
                        ),
                        observe_temperature(admin_ws, "admin", 42, started),
                    )
                    assert float(hass.states.get(sensor).state) == 42
                    await replacement.send_json(
                        {"id": 2, "type": "unsubscribe_events", "subscription": 1}
                    )
                    async with asyncio.timeout(5):
                        while True:
                            response = await receive_event(
                                replacement, "resident_reconnect"
                            )
                            if response.get("id") == 2:
                                assert response["success"]
                                break
        finally:
            projection_measurement.stop()
            if observation_measurement:
                observation_measurement.stop()
            Peer.temperature = temperature
            await coordinator.async_refresh()
            for token in tokens:
                hass.auth.async_remove_refresh_token(token)
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == counters
        assert projection_times
        assert metrics["admin"]["patch_events"] > 0
        assert metrics["resident"]["patch_events"] > 0
        if observation_update:
            metrics["observation_projection"] = observation_metrics
        metrics["backend_projection"] = {
            "calls": len(projection_times),
            "total_seconds": sum(projection_times),
            "max_seconds": max(projection_times),
            "samples_seconds": projection_times,
        }
        print(
            "NATIVE_CONTRACT concurrent dashboard reconnect " + json.dumps(metrics),
            flush=True,
        )

        # Authenticate against the real HA websocket and exercise registration,
        # schemas, permissions and the native action context, not just wrappers.
        listed = await dashboard_request(admin, "deltasol/dashboard/list")
        assert listed["success"]
        assert listed["result"][0]["id"] == entry.entry_id
        report_started = time.monotonic()
        report_cpu = time.process_time()
        report_task = asyncio.create_task(
            dashboard_request(
                admin, "deltasol/dashboard/engineering", entry_id=entry.entry_id
            )
        )
        # Sample an independent authenticated native HA request while the
        # complete report is being produced. Record latency, not layout or
        # an exact executor implementation.
        independent_latencies = []
        while not report_task.done():
            started = time.monotonic()
            independent = await dashboard_request(admin, "get_config")
            assert independent["success"]
            independent_latencies.append(time.monotonic() - started)
            await asyncio.sleep(0.05)
        report = await report_task
        report_elapsed = time.monotonic() - report_started
        assert independent_latencies
        p95 = sorted(independent_latencies)[
            (len(independent_latencies) * 95 + 99) // 100 - 1
        ]
        print(
            "NATIVE_CONTRACT independent HA API during engineering report "
            f"samples={len(independent_latencies)} p95_seconds={p95:.3f} "
            f"max_seconds={max(independent_latencies):.3f}",
            flush=True,
        )
        report_cpu = time.process_time() - report_cpu
        assert report["success"]
        payload = report["result"]
        assert payload["encoding"] == "gzip+base64"
        wire_size = len(json.dumps(payload).encode())
        assert wire_size < 4 * 1024 * 1024 - 512
        decoded = json.loads(gzip.decompress(base64.b64decode(payload["data"])))
        assert decoded["operational_contracts_source"]["changeset"] == (
            f"{CHANGESET:08X}"
        )
        assert "Schema" in decoded["reference_inventory"]
        assert len(decoded["reference_inventory"]) > 7000
        assert decoded["metadata_pool"] and decoded["metadata_values"]
        report_json = json.dumps(decoded)
        print(
            f"ISOLATED_HA Engineering report wire={wire_size} bytes "
            f"wall={report_elapsed:.3f}s cpu={report_cpu:.3f}s",
            flush=True,
        )
        assert all(
            secret not in report_json
            for secret in ("local-test", "http-test", "test-auth")
        )
        denied = await dashboard_request(
            resident, "deltasol/dashboard/engineering", entry_id=entry.entry_id
        )
        assert not denied["success"]

        benchmark_button = registry.async_get_entity_id(
            "button", "deltasol", f"{entry.entry_id}_vbus_performance_test"
        )
        assert benchmark_button
        assert scoped_control(hass, admin, entry.entry_id, benchmark_button)["control"]
        benchmark = entry.runtime_data.performance_test
        request_before = benchmark.requested
        mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
        # Native entity ACLs, not the diagnostic entity category, deny this
        # service. The ordinary resident is also excluded from the RESOL UI.
        for user in (resident, readonly):
            response = await dashboard_request(
                user,
                "deltasol/dashboard/action",
                entry_id=entry.entry_id,
                entity_id=benchmark_button,
                value=None,
            )
            assert not response["success"]
        response = await dashboard_request(
            readonly,
            "call_service",
            domain="button",
            service="press",
            service_data={"entity_id": benchmark_button},
        )
        assert not response["success"]
        assert benchmark.requested == request_before
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        print("ISOLATED_HA native benchmark permission scope PASS", flush=True)
        from datetime import UTC, datetime, timedelta

        from homeassistant.components.recorder import get_instance

        await hass.async_block_till_done()
        await get_instance(hass).async_block_till_done()
        now = datetime.now(UTC)
        for user in (admin, resident):
            recorded = await dashboard_request(
                user,
                "history/history_during_period",
                entity_ids=[sensor],
                start_time=(now - timedelta(days=1)).isoformat(),
                end_time=now.isoformat(),
                include_start_time_state=False,
                minimal_response=False,
                no_attributes=False,
                significant_changes_only=False,
            )
            assert recorded["success"]
            observations = recorded["result"][sensor]
            assert any(
                float(row.get("lu", row.get("lc", phase_started))) < phase_started
                and row.get("s") in ("42", "42.0")
                and "a" in row
                for row in observations
            ), "Native predecessor history was not retained"
        assert (Peer.writes, Peer.saves) == before
        await qualify_native_browser(
            hass,
            admin,
            entry.entry_id,
            history_sensor=sensor,
            relay_output=select,
            exercise_relay=True,
        )
        assert (Peer.writes, Peer.saves) == (before[0] + 2, before[1])
        # The real Options Flow has now registered the panel. Exercise the
        # exact fixed EM1 browser journey on the installed packaged candidate.
        await native_fixed_module_relay(hass, entry, registry, exercise_browser=True)
        before = (Peer.writes, Peer.saves)
        print(
            "ISOLATED_HA actual admin frontend browser and native inspection PASS",
            flush=True,
        )

        response = await dashboard_request(
            admin,
            "deltasol/dashboard/action",
            entry_id=entry.entry_id,
            entity_id=select,
            value=hass.states.get(select).state,
        )
        assert response["success"]
        assert response["result"] == {
            "outcome": "observed",
            "value": hass.states.get(select).state,
        }
        response = await dashboard_request(
            resident,
            "deltasol/dashboard/action",
            entry_id=entry.entry_id,
            entity_id=select,
            value="Off",
        )
        assert not response["success"]
        assert (Peer.writes, Peer.saves) == before
        # Disable using the native options flow, verify single panel removal.
        result = await options.async_init(entry.entry_id)
        result = await options.async_configure(
            result["flow_id"],
            {
                "vbus_password": "local-test",
                "keep_connected": False,
                "enable_dashboard": False,
                "show_engineering": False,
            },
        )
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        await await_parameter_start(entry)
        assert entry.state == ConfigEntryState.LOADED
        assert "resol" not in hass.data.get(DATA_PANELS, {})
        assert not dashboard_objects(hass, admin)
        assert (Peer.writes, Peer.saves) == before
        print("ISOLATED_HA native dashboard lifecycle and role scope PASS", flush=True)
        phase_checkpoint("dashboard re-enable start")
        result = await options.async_init(entry.entry_id)
        result = await options.async_configure(
            result["flow_id"],
            {
                "vbus_password": "local-test",
                "keep_connected": False,
                "enable_dashboard": True,
                "show_engineering": True,
            },
        )
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        await await_parameter_start(entry)
        phase_checkpoint("dashboard re-enabled; manual archive start")
        await observe_capture_completion(
            hass,
            entry,
            registry,
            phase="packaged_upgrade_manual_archive",
            button=button,
        )
        if entry.runtime_data.capture_task:
            await entry.runtime_data.capture_task
        capture = entry.runtime_data.capture
        assert capture.offset == expected_config_count
        assert {d.name for d in capture.candidates} == qualification_names
        assert capture.catalog.matches(ADDRESS, CHANGESET)
        assert len(capture.catalog.definitions) == 15680
        relay = vbus_owner(entry.runtime_data)
        phase_checkpoint("manual archive persisted; native inventory start")
        started = time.monotonic()
        await refresh_external_inventory(relay)
        await hass.async_block_till_done()
        print(
            "NATIVE_CONTRACT post-reload archive "
            + json.dumps(
                {
                    "seconds": time.monotonic() - started,
                    "controls": len(relay.data.configuration),
                    "timing": relay.api.parameter_timing(),
                }
            ),
            flush=True,
        )
        diagnostic = await async_get_config_entry_diagnostics(hass, entry)
        assert (
            diagnostic["configuration_discovery"]["catalogue_source"]["compatibility"]
            == "verified"
        )
        assert_weekly_evidence(diagnostic)
        bound = vbus_owner(entry.runtime_data).data.configuration
        assert any(cap.setting.value_definition is not None for cap in bound.values())
        day = "Wsu1_Schaltuhr_Woche_TagMo_Daten"
        contract = diagnostic["configuration_discovery"]["parameters"][day]
        assert contract["reference_contract"]["catalogue_binding"] == "verified"
        assert contract["contract_status"] == "live_verified"
        control = diagnostic["configuration_controls"][day]
        assert control["weekly_program"] == 1
        assert control["active_references"] == ["Anlage_Wf4_SchaltuhrNr"]
        # A bound, unallocated day is a known contract, not a live control.
        inactive = diagnostic["configuration_discovery"]["parameters"][
            "Wsu2_Schaltuhr_Woche_TagMo_Daten"
        ]
        assert inactive["reference_contract"]["catalogue_binding"] == "verified"
        assert inactive["write_access_reason"] == "live_capability_not_confirmed"
        assert (
            diagnostic["configuration_discovery"]["parameters"][
                "Wsu0_Schaltuhr_Woche_TagMo_Daten"
            ]["write_access_reason"]
            == "reserved_native_weekly_slot"
        )

        # Read-only native commissioning choices must remain visible in the
        # actual discovery snapshot, with their exact reason and no write
        # entity. Existing operational controls are exercised below.
        for name, reason in (
            (
                "Heizung_Heizkreis1_Raumthermostat1_Option",
                "native_registration_clears_assignment",
            ),
            (
                "Heizung_Heizkreis1_ONachheizung",
                "native_registration_clears_assignment",
            ),
            (
                "Heizung_Wf2_ThBwErwaermung_OLadepumpe",
                "native_registration_clears_assignment",
            ),
            (
                "Heizung_Heizkreis1_OFernzugriff",
                "native_input_source_configuration",
            ),
            (
                "Heizung_Heizkreis1_Fernzugriff_Modus",
                "native_input_source_configuration",
            ),
            (
                "Heizung_RelaisAnforderung1_ORelais1",
                "native_output_assignment_configuration",
            ),
            (
                "Heizung_RelaisAnforderung1_Aktiviert_Modus",
                "native_function_registry_membership",
            ),
            (
                "Anlage_WTUmwaelzpumpe_Aktiviert_Modus",
                "native_menu_permanently_hidden",
            ),
        ):
            item = diagnostic["configuration_discovery"]["parameters"][name]
            assert item["write_access"] != "profile_verified"
            assert item["write_access_reason"] == reason
            assert all(
                matrix_entity(name, kind) is None
                for kind in ("number", "select", "switch")
            )

        matrix_checkpoint("exact archive and browser PASS")
        return {"admin": admin.id, "resident": resident.id, "readonly": readonly.id}

    async def matrix_topology():
        from homeassistant.helpers import device_registry as dr

        before_mixer = Peer.saves
        await matrix_number("Anlage_Wf1_Mischer_dtIntervall", 5)
        mixer_device = registry.async_get(
            matrix_entity("Anlage_Wf1_Mischer_dtIntervall", "number")
        ).device_id
        assert mixer_device != registry.async_get(sensor).device_id
        mixer = dr.async_get(hass).async_get(mixer_device)
        assert mixer.via_device_id == registry.async_get(sensor).device_id
        # This peer verifies Mixer type but does not supply Anlage_Wf1_Nr.
        # Do not present arrangement slot 1 as a confirmed instance number.
        assert mixer.name == "Mixer (slot 1)", mixer.name
        await matrix_number("Heizung_Heizkreis1_Heizkurve", 1.5)
        assert Peer.saves == before_mixer + 2
        await native_hqm_dependencies(hass, registry)
        await native_pump_dependencies(hass, registry)

        before_unit = Peer.saves
        await native_unit_dependencies(hass, registry)
        assert Peer.saves == before_unit + 4

        # The local relay has no resolved volatile role. Native speed control
        # and exact Auto/registration/readback still authorize its own bounds.
        before_speed = Peer.saves
        await matrix_number("Relais_Regler_R1_MinDrehzahl", 40)
        await matrix_number("Relais_Regler_R1_MaxDrehzahl", 70)
        assert Peer.settings[1974] == 40 and Peer.settings[1975] == 70
        assert Peer.saves == before_speed + 2
        before_limits = Peer.saves
        await matrix_set_mode(display, "°C")
        minimum = "Anlage_Wf2_Feststoffkessel_TMin"
        maximum = "Anlage_Wf2_Feststoffkessel_TMax"
        minimum_entity = matrix_entity(minimum, "number")
        assert float(hass.states.get(minimum_entity).state) == 60
        await matrix_number(minimum, 70)
        await matrix_number(maximum, 90)
        assert Peer.settings[6926] == 700 and Peer.settings[6923] == 900
        await matrix_set_mode(display, "°F")
        assert matrix_entity(minimum, "number") == minimum_entity
        assert float(hass.states.get(minimum_entity).state) == 158
        assert float(hass.states.get(matrix_entity(maximum, "number")).state) == 194
        assert Peer.saves == before_limits + 4

        # Solar settings require the observed native store, collector and output.
        # Removing a native assignment cannot leave a writable stale control.
        solar_name = "Solar_Sp1_dTein"
        solar = matrix_entity(solar_name, "number")
        assert solar and float(hass.states.get(solar).state) == 12
        before_solar = Peer.saves
        await matrix_number(solar_name, 14)
        assert Peer.settings[3579] == 70 and Peer.saves == before_solar + 1
        await native_solar_assignment_dependencies(hass, registry, entry)
        assert matrix_entity(solar_name, "number") == solar
        assert float(await matrix_observed_state(solar, 14)) == 14

        # Thermally controlled circulation has its own selected-unit pair.
        # Switching to timer-only removes the temperature controls.
        name = "Heizung_Wf1_Zirkulation_TEin"
        circulation = matrix_entity(name, "number")
        assert circulation and float(hass.states.get(circulation).state) == 104
        before_circulation = Peer.saves
        await matrix_number(name, 122)
        assert Peer.settings[11408] == 500 and Peer.saves == before_circulation + 1
        Peer.extra_values[11405] = 1
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 11405)
        assert hass.states.get(circulation).state == "unavailable"
        Peer.extra_values[11405] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 11405)
        assert matrix_entity(name, "number") == circulation
        assert float(await matrix_observed_state(circulation, 122)) == 122
        assert Peer.saves == before_circulation + 1

        # Native solar sequence settings remain tied to live topology/flags.
        before_sequence = Peer.saves
        for name, value in (
            ("Solar_Pendelpause", 3),
            ("Solar_Umwaelzzeit", 20),
            ("Solar_Pausendrehzahl", 40),
            ("Solar_Pumpenverzoegerung", 25),
        ):
            await matrix_number(name, value)
        assert Peer.saves == before_sequence + 4
        sequence = matrix_entity("Solar_Pendelpause", "number")
        Peer.extra_values[3612] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 3612)
        assert hass.states.get(sequence).state == "unavailable"
        Peer.extra_values[3612] = 3
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 3612)
        assert matrix_entity("Solar_Pendelpause", "number") == sequence
        assert float(await matrix_observed_state(sequence, 3)) == 3
        assert Peer.saves == before_sequence + 4

        # Return mixing uses the selected-unit parent and live assignments.
        mixing = "Anlage_Wf3_RLBeimischung_dTEin"
        target = matrix_entity(mixing, "number")
        assert target and float(hass.states.get(target).state) == 10
        before_mixing = Peer.saves
        await matrix_number(mixing, 11)
        assert Peer.settings[7261] == 55 and Peer.saves == before_mixing + 1
        try:
            await matrix_number(mixing, 6)
        except HomeAssistantError:
            pass
        else:
            raise AssertionError("Invalid return mixing pair accepted")
        Peer.extra_values[7102] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 7102)
        assert hass.states.get(target).state == "unavailable"
        Peer.extra_values[7102] = 2
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 7102)
        assert matrix_entity(mixing, "number") == target
        assert float(await matrix_observed_state(target, 11)) == 11
        assert Peer.saves == before_mixing + 1
        for suffix, value in (
            ("dTSoll", -20),
            ("Mischerlaufzeit", 120),
            ("Mischerstellzeit", 5),
        ):
            await matrix_number(f"Anlage_Wf3_RLBeimischung_{suffix}", value)
        assert Peer.settings[7267] == -100 and Peer.settings[7273] == 120
        assert Peer.settings[7274] == 5 and Peer.saves == before_mixing + 4

        # Dedicated solar functions have their own assignments, not the
        # generic optional Type slot. All actions use native Number services.
        bypass = "Solar_Wf1_Bypass_dTein"
        target = matrix_entity(bypass, "number")
        assert target and float(hass.states.get(target).state) == 12
        before_bypass = Peer.saves
        await matrix_number(bypass, 14)
        Peer.extra_values[3550] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 3550)
        assert hass.states.get(target).state == "unavailable"
        Peer.extra_values[3550] = 5
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 3550)
        assert matrix_entity(bypass, "number") == target
        assert float(await matrix_observed_state(target, 14)) == 14
        for name, value in (
            ("Solar_Wf1_CsBypass_Einstrahlung", 250),
            ("Solar_Wf1_CsBypass_Verzoegerung", 150),
            ("Solar_Wf1_Zieltemperatur_Zieltemperatur", 158),
            ("Solar_Wf1_Zieltemperatur_Anstieg", 6),
        ):
            await matrix_number(name, value)
        assert Peer.settings[3908] == 70 and Peer.settings[3991] == 250
        assert Peer.settings[3992] == 150 and Peer.settings[4344] == 700
        assert Peer.settings[4347] == 30 and Peer.saves == before_bypass + 5

        # Independently exercise both newly added native Solar families.
        tube = "Solar_Wf1_Roehrenkollektor"
        exchanger = "Solar_Wf1_ExtWT"
        before_solar_families = Peer.saves
        for suffix, value in (
            ("tBeginn", 390),
            ("tEnde", 450),
            ("Laufzeit", 40),
            ("Pausezeit", 12),
        ):
            await matrix_number(tube + "_" + suffix, value)
        for suffix, value in (
            ("Nachlaufzeit", 4),
            ("Mindestlaufzeit", 5),
            ("dTein", 14),
            ("dTaus", 10),
            ("ZieltemperaturSekundaer", 140),
            ("dTAnstieg", 6),
        ):
            await matrix_number(exchanger + "_" + suffix, value)
        assert Peer.saves == before_solar_families + 10
        for name, value in ((tube + "_tBeginn", 450), (exchanger + "_dTein", 10)):
            try:
                await matrix_number(name, value)
            except HomeAssistantError:
                pass
            else:
                raise AssertionError("Invalid Solar pair accepted")
        assert Peer.saves == before_solar_families + 10
        await native_solar_topology_dependencies(
            hass, registry, entry, full_rotation=True
        )

        matrix_checkpoint("native solar topology PASS")

    async def matrix_configuration(admin, resident):
        before_comfort = Peer.saves
        for suffix, value in (
            ("TSommerTag", 86),
            ("TSommerNacht", 50),
            ("tSommerTagEin", 555),
            ("tSommerTagAus", 1275),
            ("Raumthermostat1_dTAbsenkung", 12),
        ):
            await matrix_number("Heizung_Heizkreis1_" + suffix, value)
        assert Peer.saves == before_comfort + 5
        day_clock = matrix_entity("Heizung_Heizkreis1_tSommerTagEin", "number")
        Peer.settings[13740] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 13740)
        assert hass.states.get(day_clock).state == "unavailable"
        Peer.settings[13740] = 1
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 13740)
        assert matrix_entity("Heizung_Heizkreis1_tSommerTagEin", "number") == day_clock
        assert float(await matrix_observed_state(day_clock, 555)) == 555

        before_operating = Peer.saves
        for name, value in (
            ("Heizung_Heizkreis1_Nachheizung_dTEin", -9),
            ("Heizung_Heizkreis1_Nachheizung_dTAus", 12),
            ("Heizung_Heizkreis1_Nachheizung_tFruehstart", 90),
            ("Heizung_Heizkreis1_Nachheizung_tBlockierung", 45),
            ("Heizung_Heizkreis1_Kuehlung_Timer_tEin", 555),
            ("Heizung_Heizkreis1_Kuehlung_Timer_tAus", 1215),
            ("Anlage_WTUmwaelzpumpe_SollDrehzahl", 50),
            ("Anlage_WTUmwaelzpumpe_Nachlaufzeit", 30),
            ("Anlage_WTUmwaelzpumpe_RuhemodusDauer", 12.5),
            ("Heizung_RelaisPumpe1_Anlauf_dtAnlauf", 75),
            ("Heizung_RelaisPumpe1_Nachlauf_TNachlauf", 140),
        ):
            await matrix_number(name, value)
        assert Peer.saves == before_operating + 11
        for name, value in (
            ("Heizung_Heizkreis1_Nachheizung_dTEin", 12),
            ("Heizung_Heizkreis1_Kuehlung_Timer_tEin", 556),
            ("Anlage_WTUmwaelzpumpe_RuhemodusDauer", 12.6),
        ):
            try:
                await matrix_number(name, value)
            except HomeAssistantError:
                pass
            else:
                raise AssertionError("Invalid operating value accepted")
        assert Peer.saves == before_operating + 11
        early = matrix_entity("Heizung_Heizkreis1_Nachheizung_tFruehstart", "number")
        Peer.settings[13714] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 13714)
        assert hass.states.get(early).state == "unavailable"
        Peer.settings[13714] = 1
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 13714)
        assert float(await matrix_observed_state(early, 90)) == 90
        assert (
            matrix_entity("Heizung_Heizkreis1_Nachheizung_tFruehstart", "number")
            == early
        )

        pump = matrix_entity("Heizung_RelaisPumpe1_Nachlauf_TNachlauf", "number")
        Peer.extra_values[11189] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 11189)
        assert hass.states.get(pump).state == "unavailable"
        Peer.extra_values[11189] = 6
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 11189)
        assert float(await matrix_observed_state(pump, 140)) == 140

        before_native = Peer.saves
        for name, value in (
            ("Heizung_Heizkreis1_MischerIntervall", 6),
            ("Heizung_Heizkreis1_Mischer_dTEin", 4),
            ("Heizung_Heizkreis1_Mischer_dTAus", 2.4),
            ("Heizung_RelaisAnforderung1_Mindestlaufzeit_tMin", 15),
            ("Anlage_Wf5_Funktionsblock_dtMindestausschaltzeit", 75),
        ):
            await matrix_number(name, value)
        assert Peer.saves == before_native + 5
        for name, value in (
            ("Heizung_Heizkreis1_Mischer_dTEin", 3.2),
            ("Heizung_RelaisAnforderung1_Mindestlaufzeit_tMin", 16),
        ):
            try:
                await matrix_number(name, value)
            except HomeAssistantError:
                pass
            else:
                raise AssertionError("Invalid native timing/mixer value accepted")
        assert Peer.saves == before_native + 5
        mixer = matrix_entity("Heizung_Heizkreis1_MischerIntervall", "number")
        Peer.extra_values[13780] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 13780)
        assert hass.states.get(mixer).state == "unavailable"
        Peer.extra_values[13780] = 3
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 13780)
        assert float(await matrix_observed_state(mixer, 6)) == 6

        before_curve = Peer.saves
        root = "Heizung_Heizkreis1_Heizsystem_"
        Peer.extra_values[13978] = 3
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 13978)
        await hass.async_block_till_done()
        for suffix, value in (
            ("Gerade_TAussen1", 32),
            ("Gerade_TAussen2", 32),
            ("Gerade_TVorlauf1", 122),
            ("Gerade_TVorlauf2", 158),
        ):
            await matrix_number(root + suffix, value)
        assert Peer.saves == before_curve + 4
        Peer.extra_values[13978] = 4
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 13978)
        await hass.async_block_till_done()
        await matrix_number(root + "Raum_TStart", 122)
        aggregation = matrix_entity(root + "Raumeinfluss_Abweichung", "select")
        assert aggregation
        await matrix_set_mode(aggregation, "Maximum")
        assert Peer.saves == before_curve + 6
        Peer.extra_values[13978] = 5
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 13978)
        await hass.async_block_till_done()
        await matrix_number(root + "Raumeinfluss_Faktor", 7)
        assert Peer.saves == before_curve + 7
        await native_heating_room_dependencies(hass, registry, entry)
        Peer.extra_values[13978] = 1
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 13978)

        async def change_request(entity_id, action, token):
            payload = {
                "entry_id": entry.entry_id,
                "entity_id": entity_id,
                "value": None,
                "change_action": action,
                "change_token": token,
            }
            before = Peer.saves
            denied = await dashboard_request(
                resident, "deltasol/dashboard/action", **payload
            )
            assert not denied["success"] and Peer.saves == before
            return await dashboard_request(
                admin, "deltasol/dashboard/action", **payload
            )

        # The native report/reload and configuration-journal regression is
        # one journey: exercise it before the logging setting is changed
        # below. No separate developer or final-upgrade repetition.
        prior = vbus_owner(entry.runtime_data).data
        cohort = set(prior.capabilities) | set(prior.configuration)
        mixer = matrix_entity("Anlage_Wf1_Mischer_TZiel", "number")
        assert mixer and hass.states.get(mixer).state not in (
            "unknown",
            "unavailable",
        )
        native_entities = {
            row.unique_id: row.entity_id
            for row in registry.entities.values()
            if row.config_entry_id == entry.entry_id
            and row.unique_id in cohort
            and not row.disabled_by
            and (state := hass.states.get(row.entity_id)) is not None
            and state.state not in ("unknown", "unavailable")
        }
        await native_vbus_performance_test(hass, entry, registry)
        with patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 0.05):
            await native_configuration_change_lifecycle(
                hass, entry, registry, request=change_request
            )
            # Journal readiness proves only its logging Number. Before the
            # next semantic action, prove the complete earlier live cohort
            # autonomously returned on the actual replacement owner.
            restored = vbus_owner(entry.runtime_data)
            mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
            await await_native_control_recovery(restored, cohort)
            await hass.async_block_till_done()
            assert restored.data.controller == prior.controller
            assert restored.data.changeset == prior.changeset
            for uid, target in native_entities.items():
                row = registry.async_get(target)
                assert row and row.unique_id == uid, (uid, target)
                state = hass.states.get(target)
                assert state and state.state not in ("unknown", "unavailable"), target
            assert matrix_entity("Anlage_Wf1_Mischer_TZiel", "number") == mixer
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
            print("NATIVE_CONTRACT configuration reload full cohort PASS", flush=True)

        matrix_checkpoint("configuration journal and recovery PASS")

    async def matrix_operating(admin, resident, readonly):
        before_cooling = Peer.saves
        await matrix_number("Anlage_Wf1_Mischer_TZiel", 158)
        await matrix_number("SDKarte_Logging_Intervall", 120)
        logging_method = matrix_entity("SDKarte_Logging_Methode", "select")
        await matrix_set_mode(logging_method, "Cyclic (overwrite oldest)")
        invert = matrix_entity("Display_Invertiert", "switch")
        await matrix_native_action(
            "switch", "turn_on", {"entity_id": invert}, blocking=True
        )
        cooling = "Heizung_Heizkreis1_Kuehlung_"
        await matrix_number(cooling + "Aussen_TAussen", 86)
        await matrix_number(cooling + "Kuehlsystem_TVorlauf", 50)
        assert Peer.saves == before_cooling + 6
        Peer.extra_values[14075] = 1
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 14075)
        await hass.async_block_till_done()
        for suffix, value in (
            ("TAussen1", 68),
            ("TVorlauf1", 50),
            ("TAussen2", 86),
            ("TVorlauf2", 68),
        ):
            await matrix_number(cooling + "Kuehlsystem_" + suffix, value)
        assert Peer.saves == before_cooling + 10
        constant = matrix_entity(cooling + "Kuehlsystem_TVorlauf", "number")
        assert hass.states.get(constant).state == "unavailable"
        Peer.extra_values[14075] = 0
        Peer.extra_values[18231] = 1
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 14075, 18231)
        assert hass.states.get(logging_method).state == "unavailable"
        Peer.extra_values[18231] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 18231)
        assert (
            await matrix_observed_state(logging_method, "Cyclic (overwrite oldest)")
            == "Cyclic (overwrite oldest)"
        )
        assert float(await matrix_observed_state(constant, 50)) == 50

        matrix_checkpoint("thermal/cooling PASS")
        before_priority = Peer.saves
        await matrix_number("Solar_Sp1_Vorrang", 2)
        await matrix_number("Anlage_Wf6_Waermeaustausch_HMinMax", 5)
        assert Peer.saves == before_priority + 2
        try:
            await matrix_number("Solar_Sp1_Vorrang", 3)
        except HomeAssistantError:
            pass
        else:
            raise AssertionError("Priority exceeds actual native store count")
        assert Peer.saves == before_priority + 2
        Peer.extra_values[7835] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 7835)
        assert (
            hass.states.get(
                matrix_entity("Anlage_Wf6_Waermeaustausch_HMinMax", "number")
            ).state
            == "unavailable"
        )
        Peer.extra_values[7835] = 2
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 7835)
        assert (
            float(
                hass.states.get(
                    matrix_entity("Anlage_Wf6_Waermeaustausch_HMinMax", "number")
                ).state
            )
            == 5
        )

        before_analogue = Peer.saves
        root = "Heizung_RelaisAnforderung1_Ausgang_"
        for suffix, value in (
            ("dTSollVorlauf", 14),
            ("Vorlauf_dTHysterese", 3),
            ("Vorlauf_dVKorrektur", 0.2),
            ("Vorlauf_dtIntervall", 35),
        ):
            await matrix_number(root + suffix, value)
        assert Peer.saves == before_analogue + 4
        interval = matrix_entity(root + "Vorlauf_dtIntervall", "number")
        Peer.extra_values[10775] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 10775)
        assert hass.states.get(interval).state == "unavailable"
        Peer.extra_values[10775] = 2
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 10775)
        assert float(await matrix_observed_state(interval, 35)) == 35

        matrix_checkpoint("priority/analogue PASS")
        before_spread = Peer.saves
        name = "Solar_Spreizladung_dTDifferenz"
        await matrix_number(name, 70)
        assert Peer.saves == before_spread + 1
        spread = matrix_entity(name, "number")
        Peer.extra_values[3439] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 3439)
        assert hass.states.get(spread).state == "unavailable"
        # HA may skip a service on an already unavailable entity without
        # raising. Test the service's observable no-op separately from the
        # integration owner's mandatory rejection of an unavailable command.
        before_rejected = (Peer.writes, Peer.saves, Peer.settings[3425])
        try:
            await matrix_native_action(
                "number",
                "set_value",
                {"entity_id": spread, "value": 80},
                blocking=True,
                unavailable=True,
            )
        except HomeAssistantError:
            pass
        assert hass.states.get(spread).state == "unavailable"
        assert (Peer.writes, Peer.saves, Peer.settings[3425]) == before_rejected
        uid = registry.async_get(spread).unique_id
        try:
            await vbus_owner(entry.runtime_data).async_set_configuration(uid, 80)
        except HomeAssistantError as error:
            assert "unavailable" in str(error)
        else:
            raise AssertionError("Unavailable native parallel loading accepted")
        assert (Peer.writes, Peer.saves, Peer.settings[3425]) == before_rejected
        assert Peer.saves == before_spread + 1
        Peer.extra_values[3439] = 1
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 3439)
        assert float(await matrix_observed_state(spread, 70)) == 70

        matrix_checkpoint("spread eligibility PASS")
        # The existing mask is a function number, not the arrangement slot.
        for name, index in (
            ("Heizung_Wf2_OFeststoffkesselAus", 11436),
            ("Heizung_Heizkreis1_Nachheizung_OFeststoffkesselAus", 14037),
        ):
            target = matrix_entity(name, "switch")
            before = Peer.saves
            await matrix_native_action(
                "switch", "turn_on", {"entity_id": target}, blocking=True
            )
            assert Peer.settings[index] == 1
            assert Peer.saves == before + 1
            await matrix_native_action(
                "switch", "turn_off", {"entity_id": target}, blocking=True
            )
            assert Peer.settings[index] == 0
            assert Peer.saves == before + 2

        # Native flags use the same persistent owner as their companion Numbers.
        for flag, index, companion in (
            (
                "Anlage_Wf5_Funktionsblock_OThermostat1",
                7709,
                "Anlage_Wf5_Funktionsblock_TTh1Ein",
            ),
            (
                "Anlage_Wf5_Funktionsblock_OThermostat2",
                7710,
                "Anlage_Wf5_Funktionsblock_TTh2Ein",
            ),
            (
                "Anlage_Wf5_Funktionsblock_ODifferenz",
                7708,
                "Anlage_Wf5_Funktionsblock_dTEin",
            ),
            (
                "Anlage_Wf2_Feststoffkessel_OZieltemperatur",
                6932,
                "Anlage_Wf2_Feststoffkessel_Zieltemperatur_TZiel",
            ),
            (
                "Heizung_Wf3_BwVorerwaermung_ODifferenz",
                11700,
                "Heizung_Wf3_BwVorerwaermung_dTEin",
            ),
            ("Solar_OPausendrehzahl", 3420, "Solar_Pausendrehzahl"),
            ("Solar_OPumpenverzoegerung", 3422, "Solar_Pumpenverzoegerung"),
            ("Solar_OSpreizladung", 3424, "Solar_Spreizladung_dTDifferenz"),
            (
                "Anlage_Wf7_Ruecklaufanhebung_OSommerAus",
                8200,
                "Anlage_Wf7_Ruecklaufanhebung_TSommerAus",
            ),
            (
                "Heizung_Heizkreis1_OHeizgrenze",
                13739,
                "Heizung_Heizkreis1_TSommerTag",
            ),
            (
                "Heizung_Heizkreis1_OEnergiesparbetrieb",
                14158,
                "Heizung_Heizkreis1_Energiesparbetrieb_dtPause",
            ),
            (
                "Solar_Wf1_ExtWT_OZieltemperatur",
                4091,
                "Solar_Wf1_ExtWT_ZieltemperaturSekundaer",
            ),
            (
                "Anlage_WTUmwaelzpumpe_ONachlauf",
                10647,
                "Anlage_WTUmwaelzpumpe_Nachlaufzeit",
            ),
            (
                "Anlage_WTUmwaelzpumpe_ORuhemodus",
                10650,
                "Anlage_WTUmwaelzpumpe_RuhemodusDauer",
            ),
            (
                "Heizung_Wf2_ThBwErwaermung_ONachlaufzeit",
                11527,
                "Heizung_Wf2_ThBwErwaermung_Nachlaufzeit",
            ),
        ):
            target = matrix_entity(flag, "switch")
            number_id = matrix_entity(companion, "number")
            assert target and number_id
            original = hass.states.get(number_id).state
            before = Peer.saves
            await matrix_native_action(
                "switch", "turn_off", {"entity_id": target}, blocking=True
            )
            assert Peer.settings[index] == 0 and Peer.saves == before + 1
            assert hass.states.get(target).state == "off"
            assert hass.states.get(number_id).state == "unavailable"
            await matrix_native_action(
                "switch", "turn_on", {"entity_id": target}, blocking=True
            )
            assert Peer.settings[index] == 1 and Peer.saves == before + 2
            assert hass.states.get(target).state == "on"
            assert hass.states.get(number_id).state == original

        matrix_checkpoint("persistent flags PASS")
        # Never remove the last proven function-block predicate.
        first = matrix_entity("Anlage_Wf5_Funktionsblock_OThermostat1", "switch")
        second = matrix_entity("Anlage_Wf5_Funktionsblock_OThermostat2", "switch")
        differential = matrix_entity("Anlage_Wf5_Funktionsblock_ODifferenz", "switch")
        before_thermal = Peer.saves
        for option in (second, differential):
            await matrix_native_action(
                "switch", "turn_off", {"entity_id": option}, blocking=True
            )
        try:
            await matrix_native_action(
                "switch", "turn_off", {"entity_id": first}, blocking=True
            )
        except HomeAssistantError:
            pass
        else:
            raise AssertionError("Last function-block predicate removed")
        assert Peer.saves == before_thermal + 2
        for option in (second, differential):
            await matrix_native_action(
                "switch", "turn_on", {"entity_id": option}, blocking=True
            )
        assert Peer.saves == before_thermal + 4

        seasonal = matrix_entity("Heizung_Heizkreis1_Heizgrenze", "select")
        night = matrix_entity("Heizung_Heizkreis1_TSommerNacht", "number")
        before_seasonal = Peer.saves
        await matrix_set_mode(seasonal, "Day")
        assert Peer.settings[13740] == 0
        assert hass.states.get(night).state == "unavailable"
        await matrix_set_mode(seasonal, "Day/Night")
        assert Peer.settings[13740] == 1
        assert hass.states.get(night).state != "unavailable"
        await matrix_set_mode(seasonal, "Day/Night")
        assert Peer.saves == before_seasonal + 2

        heating_mode = matrix_entity("Heizung_Heizkreis1_Betriebsart", "select")
        assert heating_mode and hass.states.get(heating_mode).state == "Auto"
        assert not matrix_entity("Heizung_Heizkreis2_Betriebsart", "select")

        async def reject_mode(target, option):
            try:
                await matrix_set_mode(target, option)
            except HomeAssistantError as error:
                return str(error)
            raise AssertionError("Invalid heating mode accepted")

        before = Peer.saves
        await reject_mode(heating_mode, "Holiday")
        assert Peer.saves == before
        denied = await dashboard_request(
            readonly,
            "deltasol/dashboard/action",
            entry_id=entry.entry_id,
            entity_id=heating_mode,
            value="Day",
        )
        assert not denied["success"] and Peer.saves == before
        await qualify_native_browser(
            hass, readonly, entry.entry_id, readonly_control=heating_mode
        )
        assert Peer.saves == before
        # The resident actually changes the mode from the installed HA UI.
        await qualify_native_browser(
            hass,
            resident,
            entry.entry_id,
            heating_mode=heating_mode,
            history_sensor=sensor,
            relay_output=select,
        )
        assert Peer.saves == before + 1 and Peer.settings[14014] == 1
        print("ISOLATED_HA actual resident frontend action PASS", flush=True)
        # Repeat via the authenticated endpoint: it must remain a no-op.
        changed = await dashboard_request(
            resident,
            "deltasol/dashboard/action",
            entry_id=entry.entry_id,
            entity_id=heating_mode,
            value="Day",
        )
        assert changed["success"] and changed["result"] == {
            "outcome": "observed",
            "value": "Day",
        }
        await matrix_set_mode(heating_mode, "Day")
        assert Peer.saves == before + 1 and Peer.settings[14014] == 1
        await matrix_number("Urlaubsfunktion_Tage", 7)
        await matrix_set_mode(heating_mode, "Holiday")
        assert Peer.settings[14014] == 4
        holiday = matrix_entity("Heizung_Heizkreis1_OUrlaub", "switch")
        assert holiday
        await matrix_native_action(
            "switch", "turn_on", {"entity_id": holiday}, blocking=True
        )
        assert Peer.settings[14176] == 1
        assert Peer.settings[14014] == 4  # not an implicit operating-mode write
        await reject_mode(heating_mode, "Auto")
        assert Peer.saves == before + 4
        await matrix_number("Urlaubsfunktion_Tage", 0)
        await matrix_set_mode(heating_mode, "Day")
        assert Peer.saves == before + 6 and Peer.settings[14014] == 1
        Peer.extra_values[14534] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 14534)
        await hass.async_block_till_done()
        independent = matrix_entity("Heizung_Heizkreis2_Betriebsart", "select")
        assert independent
        await matrix_set_mode(independent, "Night")
        previous = hass.states.get(independent)
        assert previous.state == "Night", previous
        mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
        Peer.extra_values[14534] = 1
        error = await reject_mode(independent, "Off")
        evidence = {
            "error": error,
            "state": hass.states.get(independent),
            "previous": previous,
            "peer_coupling": Peer.extra_values[14534],
            "peer_mode": Peer.settings[14509],
        }
        assert Peer.saves == before + 7 and Peer.settings[14509] == 2, evidence
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations, evidence
        controls = await native_configuration_evidence(hass, entry)
        require_inactive_configuration(hass, independent, previous, controls)
        assert matrix_entity("Heizung_Heizkreis1_Betriebsart", "select") == heating_mode
        assert hass.states.get(heating_mode).state == "Day"

        matrix_checkpoint("heating modes PASS")
        # Operational flags are persisted through the existing writer. A
        # disabled parent hides its child without rewriting that preference.
        for name, index in (
            ("Heizung_Wf2_OUrlaubAus", 11432),
            ("Heizung_Wf2_OSolarAus", 11433),
            ("Heizung_Wf2_SolarAus_OTSoll", 11435),
            ("Heizung_Heizkreis1_Nachheizung_OSolarAus", 14141),
            ("Heizung_Heizkreis1_Nachheizung_SolarAus_OTSoll", 14143),
            ("Solar_Wf8_NhUnterdrueckung_OSpSoll", 5302),
        ):
            # The earlier reload restores its known live cohort, not every
            # conditional setting of a later semantic scenario. Observe
            # this exact control autonomously before attempting its write.
            # Do not force discovery or treat an incorrect value as delay.
            relay = vbus_owner(entry.runtime_data)
            uid = f"isolated-gateway_7112_{name}_configuration"
            assert Peer.settings[index] == 0, (name, Peer.settings[index])
            snapshot = relay.data
            initial = matrix_entity(name, "switch")
            initial_state = hass.states.get(initial) if initial else None
            started = time.monotonic()
            try:
                await await_native_control_recovery(relay, {uid})
                await hass.async_block_till_done()
                switch = matrix_entity(name, "switch")
                assert switch, name
                assert await matrix_observed_state(switch) == "off", name
            except AssertionError as error:
                current = relay.data
                controls = await native_configuration_evidence(hass, entry)
                setting = next(
                    (item for item in current.profile.settings if item.name == name),
                    None,
                )
                expected = setting.expected if setting else {name: index}
                raise AssertionError(
                    "Coordination switch native precondition failed",
                    {
                        "parameter": name,
                        "initial_state": str(initial_state),
                        "initial_live": uid in snapshot.configuration,
                        "initial_quality": snapshot.property_quality(uid),
                        "current": controls.get(name),
                        "peer_values": {
                            key: Peer.extra_values.get(idx, Peer.settings.get(idx))
                            for key, idx in expected.items()
                        },
                        "current_quality": current.property_quality(uid),
                        "selectors": current.selector_coverage,
                        "pending_names": sorted(relay._pending_names),
                        "elapsed_seconds": time.monotonic() - started,
                    },
                ) from error
            print(
                f"NATIVE_COORDINATION {name} "
                f"initial_live={uid in snapshot.configuration} "
                f"ready_seconds={time.monotonic() - started:.3f}",
                flush=True,
            )
            before_coordination = Peer.saves
            await matrix_native_action(
                "switch", "turn_on", {"entity_id": switch}, blocking=True
            )
            assert Peer.settings[index] == 1
            assert Peer.saves == before_coordination + 1

        arrangement_activity = matrix_entity("Anlage_Wf1_Aktiviert_Modus", "select")
        assert arrangement_activity
        target = matrix_entity("Anlage_Wf1_Mischer_TZiel", "number")
        assert target
        before_activity = Peer.saves
        previous_target = Peer.settings[6629]
        await matrix_set_mode(arrangement_activity, "Deactivated")
        assert Peer.settings[6566] == 0
        assert hass.states.get(target).state == "unavailable"
        await matrix_set_mode(arrangement_activity, "Deactivated")
        assert Peer.saves == before_activity + 1
        await matrix_set_mode(arrangement_activity, "External switch")
        assert Peer.settings[6566] == 2
        await matrix_set_mode(arrangement_activity, "Activated")
        assert Peer.settings[6566] == 1
        assert Peer.settings[6629] == previous_target
        assert hass.states.get(target).state != "unavailable"
        assert Peer.saves == before_activity + 3
        circulation_activity = matrix_entity("Heizung_Wf1_Aktiviert_Modus", "select")
        assert circulation_activity
        # Change only the independent peer's installed variant. The native HA
        # action edits activity, not allocation, sensor or variant preferences.
        for variant in range(5):
            Peer.extra_values[11405] = variant
            await refresh_external_inventory(vbus_owner(entry.runtime_data), 11405)
            await hass.async_block_till_done()
            await matrix_set_mode(circulation_activity, "Deactivated")
            before = Peer.saves
            if variant in (1, 2, 4):
                Peer.extra_values[18427] = 0
                await reject_mode(circulation_activity, "Activated")
                assert Peer.saves == before
                Peer.extra_values[18427] = 1
            if variant in (3, 4):
                Peer.extra_values[11311] = 0
                await reject_mode(circulation_activity, "External switch")
                assert Peer.saves == before
                Peer.extra_values[11311] = 3
            await matrix_set_mode(circulation_activity, "External switch")
            await matrix_set_mode(circulation_activity, "Activated")
            await matrix_set_mode(circulation_activity, "Activated")
            assert Peer.saves == before + 2
            assert Peer.settings[11273] == 1
            assert Peer.extra_values[11405] == variant
            assert Peer.extra_values[11346] == 2
        Peer.extra_values[11405] = 0
        await refresh_external_inventory(vbus_owner(entry.runtime_data), 11405)
        await hass.async_block_till_done()
        # Existing dedicated solar functions use the same activity owner.
        for root, index, companion in (
            ("Solar_Wf1_Roehrenkollektor", 3834, "_Laufzeit"),
            ("Solar_Wf1_Bypass", 3888, "_dTein"),
            ("Solar_Wf1_CsBypass", 3981, "_Einstrahlung"),
            ("Solar_Wf1_Zieltemperatur", 4335, "_Zieltemperatur"),
        ):
            activity = matrix_entity(root + "_Aktiviert_Modus", "select")
            target = matrix_entity(root + companion, "number")
            assert activity and target
            before = Peer.saves
            previous_value = hass.states.get(target).state
            await matrix_set_mode(activity, "Deactivated")
            assert Peer.settings[index] == 0
            assert hass.states.get(target).state == "unavailable"
            await matrix_set_mode(activity, "External switch")
            assert Peer.settings[index] == 2
            await matrix_set_mode(activity, "Activated")
            await matrix_set_mode(activity, "Activated")
            assert Peer.saves == before + 3
            assert hass.states.get(target).state == previous_value

        matrix_checkpoint("activity variants PASS")
        delay_root = "Anlage_Wf5_Funktionsblock"
        delay_flag = matrix_entity(delay_root + "_OMindestausschaltzeit", "switch")
        delay = matrix_entity(delay_root + "_dtMindestausschaltzeit", "number")
        assert delay_flag and delay
        before = Peer.saves
        original_duration = Peer.settings[7748]
        for service, raw in (("turn_off", 0), ("turn_on", 1), ("turn_on", 1)):
            await matrix_native_action(
                "switch", service, {"entity_id": delay_flag}, blocking=True
            )
            assert Peer.settings[7747] == raw
            if raw:
                assert hass.states.get(delay).state != "unavailable"
            else:
                assert hass.states.get(delay).state == "unavailable"
            assert Peer.settings[7748] == original_duration
        assert Peer.saves == before + 2

        for root, suffix, index in (
            ("Anlage_Wf5_Funktionsblock", "OBezugsrelais", 7739),
            ("Anlage_Wf9_Parallelrelais", "ONachlauf", 8629),
            ("Anlage_Wf9_Parallelrelais", "OVerzoegerung", 8631),
        ):
            flag = matrix_entity(root + "_" + suffix, "switch")
            assert flag
            before = Peer.saves
            await matrix_native_action(
                "switch", "turn_on", {"entity_id": flag}, blocking=True
            )
            assert Peer.settings[index] == 1 and Peer.saves == before + 1
            await matrix_native_action(
                "switch", "turn_on", {"entity_id": flag}, blocking=True
            )
            assert Peer.saves == before + 1
        await native_arrangement_activity_dependencies(hass, entry, registry)

        parallel_activity = matrix_entity("Anlage_Wf9_Aktiviert_Modus", "select")
        assert parallel_activity
        before = Peer.saves
        await matrix_set_mode(parallel_activity, "Deactivated")
        assert Peer.settings[8574] == 0
        await matrix_set_mode(parallel_activity, "External switch")
        assert Peer.settings[8574] == 2
        await matrix_set_mode(parallel_activity, "Activated")
        assert Peer.settings[8574] == 1 and Peer.saves == before + 3
        assert Peer.extra_values[8600] == 71 and Peer.extra_values[8624] == 257
        assert Peer.settings[8629] == Peer.settings[8631] == 1

        runtime = matrix_entity("Heizung_RelaisAnforderung1_OMindestlaufzeit", "switch")
        duration = matrix_entity(
            "Heizung_RelaisAnforderung1_Mindestlaufzeit_tMin", "number"
        )
        assert runtime and duration
        before = Peer.saves
        original_duration = Peer.settings[10799]
        for action, expected in (("turn_off", 0), ("turn_on", 1)):
            await matrix_native_action(
                "switch", action, {"entity_id": runtime}, blocking=True
            )
            assert Peer.settings[10798] == expected
            if expected:
                assert hass.states.get(duration).state != "unavailable"
            else:
                assert hass.states.get(duration).state == "unavailable"
            assert Peer.settings[10799] == original_duration
        assert Peer.saves == before + 2

        room_activation = matrix_entity(
            "Heizung_Heizkreis1_Raumthermostat1_Aktiviert", "select"
        )
        assert room_activation
        before_room = Peer.saves
        await matrix_set_mode(room_activation, "Deactivated")
        assert Peer.settings[13820] == 0
        assert Peer.settings[13830] > 0
        await matrix_set_mode(room_activation, "Activated")
        assert Peer.settings[13820] == 1
        assert Peer.saves == before_room + 2
        room_target = matrix_entity(
            "Heizung_Heizkreis1_Raumthermostat1_TRaum", "number"
        )
        assert room_target
        room_state = hass.states.get(room_target)
        original = float(room_state.state)
        step = float(room_state.attributes["step"])
        updated = round(original + step, 6)
        assert updated <= float(room_state.attributes["max"])
        assert Peer.settings[60] == 1
        assert original == 68 and updated == 70 and step == 2
        raw_before = Peer.settings[ROOM_SETPOINT]
        before_room = Peer.saves
        await qualify_native_browser(
            hass,
            resident,
            entry.entry_id,
            numeric_control=(room_target, (updated, original)),
            numeric_peer_index=ROOM_SETPOINT,
        )
        assert Peer.settings[ROOM_SETPOINT] == raw_before
        assert Peer.saves == before_room + 2
        print("ISOLATED_HA resident setpoint and restored readback PASS", flush=True)
        for native, choices, index in (
            ("Heizung_RelaisPumpe1_Anlauf_Modus", ("Temperature", "Time"), 11178),
            ("Heizung_Heizkreis1_Nachheizung_Modus", ("On/Off", "Thermostat"), 13706),
        ):
            mode_entity = matrix_entity(native, "select")
            assert mode_entity
            before = Peer.saves
            original = Peer.settings[index]
            for choice in choices:
                await matrix_set_mode(mode_entity, choice)
            assert Peer.settings[index] == original
            assert Peer.saves == before + 2
        dhw_mode = matrix_entity("Heizung_Wf2_ThBwErwaermung_Modus", "select")
        cooling_mode = matrix_entity("Heizung_Heizkreis1_Kuehlung_Modus", "select")
        assert dhw_mode and cooling_mode
        before_modes = Peer.saves
        await matrix_set_mode(dhw_mode, "Zone")
        assert Peer.settings[11529] == 1
        await matrix_set_mode(dhw_mode, "Zone")
        assert Peer.saves == before_modes + 1
        await matrix_set_mode(dhw_mode, "Thermostat")
        await matrix_set_mode(cooling_mode, "Both")
        assert Peer.settings[14066] == 2
        await matrix_set_mode(cooling_mode, "Outdoor")
        assert Peer.saves == before_modes + 4
        for name, index in (
            ("Heizung_Wf2_OBetriebsartenschalterAus", 11438),
            ("Heizung_Wf2_ThBwErwaermung_OManuelleAufheizung", 11538),
            ("Solar_Kol1_Omin", 3533),
        ):
            option = matrix_entity(name, "switch")
            assert option and hass.states.get(option).state == "off"
            before_option = Peer.saves
            await matrix_native_action(
                "switch", "turn_on", {"entity_id": option}, blocking=True
            )
            assert Peer.settings[index] == 1
            assert Peer.saves == before_option + 1

        loading = matrix_entity("Solar_Beladungstyp", "select")
        store_activity = matrix_entity("Solar_Sp1_Aktiviert_Modus", "select")
        assert loading and store_activity
        before_solar = Peer.saves
        await matrix_set_mode(loading, "Successive")
        assert Peer.settings[3417] == 1
        await matrix_set_mode(loading, "Pendulum")
        assert Peer.settings[3417] == 0
        before_store = {i: Peer.settings[i] for i in (3579, 3582, 3585, 3588, 3591)}
        await matrix_set_mode(store_activity, "Deactivated")
        assert Peer.settings[3604] == 0
        assert (
            hass.states.get(matrix_entity("Solar_Sp1_dTein", "number")).state
            == "unavailable"
        )
        await matrix_set_mode(store_activity, "Activated")
        assert Peer.settings[3604] == 1
        assert all(Peer.settings[i] == value for i, value in before_store.items())
        assert Peer.saves == before_solar + 4

        pulse = matrix_entity("Solar_Losreissimpuls", "number")
        assert pulse
        before_pulse = Peer.saves
        await matrix_native_action(
            "number", "set_value", {"entity_id": pulse, "value": 25}, blocking=True
        )
        assert Peer.settings[3438] == 25 and Peer.saves == before_pulse + 1
        assert float(hass.states.get(pulse).state) == 25

        circuit_activity = matrix_entity("Heizung_Heizkreis1_Aktiviert_Modus", "select")
        analog_manual = matrix_entity("Ausgang_Regler_A1_Handbetrieb", "select")
        assert circuit_activity and analog_manual
        before_circuit = Peer.saves
        assignments = {
            i: Peer.extra_values[i] for i in (13764, 13772, 13780, 13796, 13800)
        }
        await matrix_set_mode(circuit_activity, "Deactivated")
        assert Peer.settings[13689] == 0
        await matrix_set_mode(circuit_activity, "External switch")
        assert Peer.settings[13689] == 2
        await matrix_set_mode(circuit_activity, "Activated")
        assert Peer.settings[13689] == 1 and Peer.saves == before_circuit + 3
        assert all(Peer.extra_values[i] == value for i, value in assignments.items())
        before_manual = Peer.writes
        before_save = Peer.saves
        await reject_mode(analog_manual, "Min")
        await matrix_set_mode(analog_manual, "On")
        await matrix_set_mode(analog_manual, "Auto")
        assert Peer.extra_values[2612] == 2
        assert Peer.writes == before_manual + 2 and Peer.saves == before_save

        matrix_checkpoint("remaining native options PASS")

    async def matrix_weekly(admin, resident):
        from homeassistant.helpers import device_registry as dr

        timer = matrix_entity("Anlage_Wf8_OSchaltuhr", "switch")
        assert timer and hass.states.get(timer).state == "off"
        assert hass.states.get(timer).attributes["weekly_program_reference"] == 2
        before_timer = Peer.saves
        week_before = {idx: list(Peer.weekly_words[idx]) for idx in range(18432, 18439)}

        async def timer_action(action):
            await matrix_native_action(
                "switch", action, {"entity_id": timer}, blocking=True
            )

        print("NATIVE_CONTRACT expired weekly enable begin", flush=True)
        Peer.extra_values[18427] = 0
        try:
            await timer_action("turn_on")
        except HomeAssistantError:
            pass
        else:
            raise AssertionError("Expired weekly program enabled")
        finally:
            Peer.extra_values[18427] = 1
        assert Peer.saves == before_timer
        print("NATIVE_CONTRACT expired weekly enable rejected", flush=True)
        # Revalidate the actual timer and its linked program via existing
        # scoped recovery. Full autonomous discovery and topology rotation
        # have their own independent native journeys above.
        relay = vbus_owner(entry.runtime_data)
        before_recovery = (Peer.writes, Peer.saves, Peer.bulk_saves)
        await refresh_external_inventory(relay, 8331, 8377)
        assert matrix_entity("Anlage_Wf8_OSchaltuhr", "switch") == timer
        assert hass.states.get(timer).state == "off"
        assert hass.states.get(timer).attributes["weekly_program_reference"] == 2
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == before_recovery
        assert all(
            Peer.weekly_words[idx] == words for idx, words in week_before.items()
        )
        print("NATIVE_CONTRACT scoped timer recovery PASS", flush=True)
        await native_weekly_dependencies(hass, registry, entry)
        assert Peer.saves == before_timer + 3
        assert all(
            Peer.weekly_words[idx] == words for idx, words in week_before.items()
        )

        schedule = matrix_entity("Wsu1_Schaltuhr_Woche_TagMo_Daten", "text")
        assert (
            schedule and hass.states.get(schedule).state == "08:00-10:00, 18:00-20:00"
        )
        schedule_device = dr.async_get(hass).async_get(
            registry.async_get(schedule).device_id
        )
        assert schedule_device.via_device_id == registry.async_get(sensor).device_id
        assert schedule_device.name == "RESOL Weekly program 1"
        assert set(hass.states.get(schedule).attributes["observed_references"]) == {
            "Anlage_Wf1_SchaltuhrNr",
            "Anlage_Wf4_SchaltuhrNr",
        }
        assert hass.states.get(schedule).attributes["active_references"] == [
            "Anlage_Wf4_SchaltuhrNr"
        ]
        request = {
            "entry_id": entry.entry_id,
            "entity_id": schedule,
            "value": "08:30-10:00, 18:00-20:00",
        }
        preview = await dashboard_request(
            admin, "deltasol/dashboard/action", preview=True, **request
        )
        assert preview["success"] and Peer.bulk_saves == 0
        review = preview["result"]
        assert review["expected"] == "08:00-10:00, 18:00-20:00"
        assert len(review["references"]) == 2
        denial = await dashboard_request(
            resident, "deltasol/dashboard/action", preview=True, **request
        )
        assert not denial["success"] and Peer.bulk_saves == 0
        # The reviewed HA action itself must reject an unauthorized caller,
        # independently of dashboard visibility and websocket checks.
        try:
            await matrix_native_action(
                "deltasol",
                "save_reviewed_weekly_program",
                {
                    **request,
                    "expected": review["expected"],
                    "reference_token": review["reference_token"],
                },
                blocking=True,
                context=Context(user_id=resident.id),
            )
        except HomeAssistantError:
            pass
        else:
            raise AssertionError("Resident invoked reviewed weekly service")
        assert Peer.bulk_saves == 0
        stale = await dashboard_request(
            admin,
            "deltasol/dashboard/action",
            **request,
            expected="",
            references=review["references"],
            reference_token=review["reference_token"],
        )
        assert not stale["success"] and Peer.bulk_saves == 0
        # Two independently authenticated dashboard clients review the same
        # old day. Exactly one may commit, even when both request the same value.
        competing = await asyncio.gather(
            *(
                dashboard_request(
                    admin,
                    "deltasol/dashboard/action",
                    **request,
                    expected=review["expected"],
                    references=review["references"],
                    reference_token=review["reference_token"],
                )
                for _ in range(2)
            )
        )
        successful = [result for result in competing if result["success"]]
        assert len(successful) == 1, competing
        assert successful[0]["result"]["outcome"] == "observed"
        assert hass.states.get(schedule).state == "08:30-10:00, 18:00-20:00"
        assert Peer.weekly_words[18419] == [0x50482822, -1, -1]
        assert Peer.bulk_saves == 1
        await matrix_native_action(
            "text",
            "set_value",
            {"entity_id": schedule, "value": "08:30-10:00, 18:00-20:00"},
            blocking=True,
        )
        assert Peer.bulk_saves == 1

        async def rejected_schedule(value):
            try:
                await matrix_native_action(
                    "text",
                    "set_value",
                    {"entity_id": schedule, "value": value},
                    blocking=True,
                )
            except HomeAssistantError as error:
                return str(error)
            raise AssertionError("Invalid or uncertain weekly action accepted")

        await rejected_schedule("08:01-10:00")
        assert Peer.bulk_saves == 1
        # Wsu1 intentionally contains a valid Monday and a refused Tuesday
        # packed word. Wsu2 separately exercises the full seven-day cohort.
        await native_weekly_allocation_withdrawal(hass, registry, entry, 1, ("Mo",))
        assert matrix_entity("Wsu1_Schaltuhr_Woche_TagMo_Daten", "text") == schedule
        assert hass.states.get(schedule).state == "08:30-10:00, 18:00-20:00"
        assert Peer.bulk_saves == 1

        # Use the real admin panel after the native concurrency/negative cases.
        # Restore both values through the same UI so all downstream lifecycle
        # and rollback assertions continue from the original fixture state.
        numeric = matrix_entity("Anlage_Wf1_Mischer_dtIntervall", "number")
        original = float(hass.states.get(numeric).state)
        raw_before = Peer.settings[6625]
        saves_before = Peer.saves
        bulk_before = Peer.bulk_saves
        await qualify_native_browser(
            hass,
            admin,
            entry.entry_id,
            numeric_control=(numeric, (original + 1, original)),
            schedule_control=(schedule, ("08:00", "08:30")),
        )
        assert Peer.settings[6625] == raw_before
        assert Peer.saves == saves_before + 2
        assert Peer.bulk_saves == bulk_before + 2
        assert Peer.weekly_words[18419] == [0x50482822, -1, -1]
        print("ISOLATED_HA actual owner numeric and reviewed schedule PASS", flush=True)

        matrix_checkpoint("weekly program PASS")
        # Restore production pacing before the uncertain packed write and
        # active capture shutdown/restart lifecycle cases.
        semantic_pacing.close()
        print("ISOLATED_HA native semantic matrix PASS", flush=True)

    async def native_write_recovery(admin):
        async def undo_schedule(entity_id, token):
            return await dashboard_request(
                admin,
                "deltasol/dashboard/action",
                entry_id=entry.entry_id,
                entity_id=entity_id,
                value=None,
                change_action="undo",
                change_token=token,
            )

        bulk_before = Peer.bulk_saves
        await native_partial_weekly_write(hass, entry, registry, request=undo_schedule)
        assert Peer.bulk_saves == bulk_before + 1

        await native_partial_dependency_readback(hass, registry)

        phase_checkpoint("partial weekly and dependency readback PASS")

    async def connection_recovery():
        # The shipped candidate must exercise the optional mode as well as
        # the complete original reconnect-mode matrix above.
        await keep_connected_lifecycle(hass, entry, registry, exercise_overlap=True)
        phase_checkpoint("both connection modes PASS")

    async def fallback_recovery():
        with patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 0.05):
            await native_temperature_fallback(hass, entry, registry)
            # Restore the commissioned fixture for the next lifecycle case.
            # This explicit refresh is teardown, not autonomous recovery proof.
            await vbus_owner(entry.runtime_data).async_refresh()
            assert vbus_owner(entry.runtime_data).last_update_success

        phase_checkpoint("source fallback PASS")

    async def active_capture_shutdown():
        nonlocal stopped

        # Preserve evidence that the peer actually persisted the commissioned
        # values before stopping. A restart failure must distinguish missing
        # live authority from an incorrect test fixture or lost device setting.
        persisted = json.loads(Peer.persistent_file.read_text(encoding="utf-8"))
        assert Peer.settings[60] == persisted["60"] == 1
        assert Peer.settings[56] == persisted["56"] == 0
        assert hass.states.get(display).state == "°F"
        assert hass.states.get(daylight).state == "off"

        await native_active_capture_shutdown(
            hass, entry, button, directory, expected_config_count
        )
        stopped = True

    async def save_upgrade_boundary(next_phase, *, admin_id=None, roles=None):
        nonlocal stopped
        runtime = entry.runtime_data
        relay = vbus_owner(runtime)
        assert relay.last_update_success and runtime.capture.status == "complete"
        assert not runtime.capture_task or runtime.capture_task.done()
        boundary = {
            "next_phase": next_phase,
            "entry_id": entry.entry_id,
            "started_at": phase_started,
            "cohort": sorted(
                relay.data.capabilities.keys() | relay.data.configuration.keys()
            ),
            "capture_started_at": runtime.capture.started_at,
            "capture_offset": runtime.capture.offset,
            "admin_id": admin_id,
            "roles": roles,
        }
        if next_phase in UPGRADE_MATRIX_CONTINUATIONS:
            assert roles and len(set(roles.values())) == 3
            assert runtime.capture.catalog.matches(ADDRESS, CHANGESET)
            assert runtime.capture.offset == len(qualification_names)
            assert {d.name for d in runtime.capture.candidates} == qualification_names
        await hass.async_stop(force=True)
        stopped = True
        assert not Peer.owner.locked()
        if next_phase in (
            *UPGRADE_MATRIX_CONTINUATIONS,
            "upgrade-connection",
            "upgrade-passive",
        ):
            verify_durable_native_inventory(directory, boundary)
        write_qualification_boundary(directory, boundary)
        phase_checkpoint(f"persisted boundary {next_phase} PASS")

    try:
        # These new real process boundaries continue the same accelerated
        # loopback semantic workload; never change production recovery pacing.
        if phase in UPGRADE_MATRIX_CONTINUATIONS:
            accelerate_semantics()
        with initial_catalog:
            assert await bootstrap.async_from_config_dict(config, hass) is hass
            await hass.async_start()
            await hass.async_block_till_done()
            await qualify_http_ready(hass, initial_boot=phase == "baseline")
            if phase in ("upgrade", "restart", "rollback", *UPGRADE_CONTINUATIONS):
                # The exact predecessor also starts parameters asynchronously.
                # Rollback must observe completed live startup, not LOADED
                # with historical/unavailable controls. Never force a read or
                # write to make the rollback assertion pass.
                (initial_entry,) = [
                    item
                    for item in hass.config_entries.async_entries("deltasol")
                    if int(item.data["port"]) == 18080
                ]
                await await_parameter_start(initial_entry)
            if phase == "upgrade":
                initial = initial_entry.runtime_data
                if initial.auto_start_task:
                    await initial.auto_start_task
                if initial.capture_task:
                    await initial.capture_task
                assert initial.capture.status == "complete"
                assert initial.capture.offset == 3 and Peer.writes == 0
        if phase in UPGRADE_CONTINUATIONS:
            # Read genuine committed state, not manufactured HA storage.
            boundary = json.loads(
                (directory / "qualification-upgrade-boundary.json").read_text(
                    encoding="utf-8"
                )
            )
            assert boundary["next_phase"] == phase
            phase_started = boundary["started_at"]
            entry = initial_entry
            assert entry.entry_id == boundary["entry_id"]
            assert entry.state == ConfigEntryState.LOADED
            registry = er.async_get(hass)
            original = json.loads(
                (directory / "qualification-baseline.json").read_text(encoding="utf-8")
            )
            assert original["entry"] == entry.entry_id
            sensor = registry.async_get_entity_id(
                "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
            )
            select = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
            display = registry.async_get_entity_id(
                "select",
                "deltasol",
                "isolated-gateway_7112_TemperatureHysteresisSelector_configuration",
            )
            daylight = registry.async_get_entity_id(
                "switch",
                "deltasol",
                "isolated-gateway_7112_AutoSommerWinterzeit_configuration",
            )
            assert (sensor, select, display, daylight) == (
                original["sensor"],
                original["select"],
                original["display"],
                original["daylight"],
            )
            button = registry.async_get_entity_id(
                "button", "deltasol", f"{entry.entry_id}_configuration_discovery"
            )
            assert button
            expected_config_count = len(qualification_names)
            runtime = entry.runtime_data
            await await_native_control_recovery(vbus_owner(runtime), boundary["cohort"])
            if runtime.auto_start_task:
                await runtime.auto_start_task
            if runtime.capture_task:
                await runtime.capture_task
            assert runtime.capture.status == "complete"
            assert runtime.capture.started_at == boundary["capture_started_at"]
            assert runtime.capture.offset == boundary["capture_offset"]
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == tuple(
                boundary["peer"][key] for key in ("writes", "saves", "bulk_saves")
            )
            if phase == "upgrade-native":
                # Preserve actual wire work and all pre-existing checks, while
                # moving independent positive-control work to durable phases.
                accelerate_semantics()
                phase_checkpoint("browser and archive start")
                roles = await matrix_archive()
                await save_upgrade_boundary("upgrade-native-topology", roles=roles)
            elif phase in UPGRADE_MATRIX_CONTINUATIONS:
                assert runtime.capture.catalog.matches(ADDRESS, CHANGESET)
                assert runtime.capture.offset == len(qualification_names)
                assert {
                    d.name for d in runtime.capture.candidates
                } == qualification_names
                roles = boundary["roles"]
                assert set(roles) == {"admin", "resident", "readonly"}
                assert len(set(roles.values())) == 3
                admin, resident, readonly = [
                    await hass.auth.async_get_user(roles[role])
                    for role in ("admin", "resident", "readonly")
                ]
                assert admin and admin.is_admin
                assert resident and not resident.is_admin
                assert readonly and not readonly.is_admin
                assert resident.name == "Qualification resident"
                assert readonly.name == "Qualification reader"
                assert entry.options["enable_dashboard"]
                await hass.async_block_till_done()
                matrix_checkpoint(f"{phase} restored exact archive and live cohort")
                if phase == "upgrade-native-topology":
                    await matrix_topology()
                    await save_upgrade_boundary(
                        "upgrade-native-configuration", roles=roles
                    )
                elif phase == "upgrade-native-configuration":
                    await matrix_configuration(admin, resident)
                    await save_upgrade_boundary("upgrade-native-operating", roles=roles)
                elif phase == "upgrade-native-operating":
                    await matrix_operating(admin, resident, readonly)
                    await save_upgrade_boundary("upgrade-native-weekly", roles=roles)
                else:
                    assert phase == "upgrade-native-weekly"
                    await matrix_weekly(admin, resident)
                    await save_upgrade_boundary("upgrade-recovery", admin_id=admin.id)
            elif phase == "upgrade-recovery":
                admin = await hass.auth.async_get_user(boundary["admin_id"])
                assert admin and admin.is_admin
                await native_write_recovery(admin)
                await save_upgrade_boundary("upgrade-connection")
            elif phase == "upgrade-connection":
                await connection_recovery()
                await save_upgrade_boundary("upgrade-fallback")
            elif phase == "upgrade-fallback":
                await fallback_recovery()
                await save_upgrade_boundary("upgrade-passive")
            elif phase == "upgrade-passive":
                await native_passive_bootstrap(hass, entry, registry, directory)
                await save_upgrade_boundary("upgrade-priority-local")
            elif phase == "upgrade-priority-local":
                await native_priority_control_recovery(
                    hass, entry, registry, MAIN_R1_UID
                )
                await save_upgrade_boundary("upgrade-priority-module")
            else:
                assert phase == "upgrade-priority-module"
                await native_priority_control_recovery(hass, entry, registry, EM_UID)
                await active_capture_shutdown()
            return
        if phase == "baseline":
            flow = hass.config_entries.flow
            result = await flow.async_init(
                "deltasol",
                context={"source": "user"},
                data={"host": "127.0.0.1", "port": 18080},
            )
            assert result["step_id"] == "auth", result
            result = await flow.async_configure(
                result["flow_id"], {"username": "admin", "password": "http-test"}
            )
            assert result["step_id"] == "options", result
            result = await flow.async_configure(
                result["flow_id"], {"scan_interval": 60}
            )
            assert result["type"] == "create_entry", result
        await hass.async_block_till_done()
        (entry,) = [
            item
            for item in hass.config_entries.async_entries("deltasol")
            if int(item.data["port"]) == 18080
        ]
        if phase != "baseline":
            await persisted_generic_lifecycle(hass, directory, phase, phase_started)
        assert entry.state == ConfigEntryState.LOADED, entry
        registry = er.async_get(hass)
        sensor = registry.async_get_entity_id(
            "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
        )
        assert sensor and float(hass.states.get(sensor).state) == 42
        baseline = directory / "qualification-baseline.json"
        identity = {"entry": entry.entry_id, "sensor": sensor, "data": dict(entry.data)}
        if phase == "baseline":
            options = hass.config_entries.options
            result = await options.async_init(entry.entry_id)
            assert result["step_id"] == "init", result
            with patch("custom_components.deltasol.load_catalog", return_value=fixture):
                result = await options.async_configure(
                    result["flow_id"],
                    {"vbus_password": "local-test", "keep_connected": False},
                )
                assert result["type"] == "create_entry", result
                await hass.async_block_till_done()
                await await_parameter_start(entry)
                initial = entry.runtime_data
                if initial.auto_start_task:
                    await initial.auto_start_task
                if initial.capture_task:
                    await initial.capture_task
                assert initial.capture.status == "complete"
                assert initial.capture.offset == 3
        assert entry.options["vbus_password"] == "local-test"
        assert entry.state == ConfigEntryState.LOADED
        select = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
        assert select
        identity["select"] = select
        em_sensor = registry.async_get_entity_id(
            "sensor", "deltasol", f"isolated-gateway_{EM_SENSOR_UID}"
        )
        assert em_sensor and float(hass.states.get(em_sensor).state) == 30
        identity["em_sensor"] = em_sensor
        hqm_sensor = registry.async_get_entity_id(
            "sensor", "deltasol", f"isolated-gateway_{HQM_SENSOR_UID}"
        )
        assert hqm_sensor and float(hass.states.get(hqm_sensor).state) == 1000
        identity["hqm_sensor"] = hqm_sensor
        em = registry.async_get_entity_id("select", "deltasol", EM_UID)
        em_state = hass.states.get(em) if em else None
        assert em_state and em_state.state == "Auto", (phase, em, em_state)
        identity["em_select"] = em
        identity["display"] = registry.async_get_entity_id(
            "select",
            "deltasol",
            "isolated-gateway_7112_TemperatureHysteresisSelector_configuration",
        )
        identity["daylight"] = registry.async_get_entity_id(
            "switch",
            "deltasol",
            "isolated-gateway_7112_AutoSommerWinterzeit_configuration",
        )
        assert identity["display"] and identity["daylight"]
        # Real owner settings must survive exact-artifact upgrade and rollback.
        # The existing ID comparison includes this same native entity/device.
        from homeassistant.helpers import device_registry as naming_devices

        naming_registry = naming_devices.async_get(hass)
        named_device = registry.async_get(hqm_sensor).device_id
        if phase == "baseline":
            registry.async_update_entity(hqm_sensor, name="Owner heat output")
            naming_registry.async_update_device(
                named_device, name_by_user="Owner heat meter"
            )
        assert registry.async_get(hqm_sensor).name == "Owner heat output"
        assert (
            naming_registry.async_get(named_device).name_by_user == "Owner heat meter"
        )
        identity["hqm_device"] = named_device
        if phase in ("baseline", "upgrade"):
            # Same native no-op under concurrent normal refresh on the same
            # independent peer and production pacing in both artifacts.
            before = (Peer.sessions, Peer.reads, Peer.lookups)
            Peer.offer_waiting.clear()
            Peer.offer_release.clear()
            Peer.hold_next_offer = True
            relay = vbus_owner(entry.runtime_data)
            started = time.monotonic()
            refresh = asyncio.create_task(relay.async_refresh())
            try:
                assert await asyncio.to_thread(Peer.offer_waiting.wait, 10)
                action_started = time.monotonic()
                action = asyncio.create_task(
                    hass.services.async_call(
                        "select",
                        "select_option",
                        {"entity_id": select, "option": "On"},
                        blocking=True,
                    )
                )
                await asyncio.sleep(0)
            finally:
                Peer.offer_release.set()
            await action
            action_seconds = time.monotonic() - action_started
            await refresh
            await hass.async_block_till_done()
            assert relay.last_update_success
            select_state = hass.states.get(select)
            capability = relay.data.capabilities.get(SELECT_UID)
            assert select_state and select_state.state == "On", {
                "phase": phase,
                "entity_state": select_state.as_dict() if select_state else None,
                "current_mode": capability.current_option if capability else None,
                "known_mode": (
                    relay.data.known_relays[SELECT_UID].current_option
                    if SELECT_UID in relay.data.known_relays
                    else None
                ),
                "last_observation_at": relay.data.observation_times.get(SELECT_UID),
                "peer_mode": Peer.mode,
                "peer_raw_mode": Peer.settings.get(2019),
                "peer_writes": Peer.writes,
                "recent_relay_action": relay.last_relay_action,
                "transport": relay.api.parameter_transport_health(),
            }
            assert Peer.writes == 0 and Peer.saves == 0
            metrics = {
                "action_seconds": action_seconds,
                "total_seconds": time.monotonic() - started,
                "sessions": Peer.sessions - before[0],
                "reads": Peer.reads - before[1],
                "lookups": Peer.lookups - before[2],
                "relays": sorted(relay.data.capabilities),
                "settings": sorted(relay.data.configuration),
            }
            print(
                f"QUALIFICATION_PERFORMANCE {phase} {json.dumps(metrics)}", flush=True
            )
            metrics_path = directory / "qualification-performance.json"
            if phase == "baseline":
                comparison_ids = operational_ids(relay.data)
                assert comparison_ids
            else:
                prior = json.loads(metrics_path.read_text(encoding="utf-8"))
                assert metrics["relays"] == prior["relays"]
                comparison_ids = set(prior["cadence"]["ids"])
                assert comparison_ids <= operational_ids(relay.data)
            # Same initial fixture, same native property IDs, same window,
            # real production cooldown and normal HA scheduling on both.
            metrics["cadence"] = await scheduled_cadence(relay, comparison_ids, 65)
            print(
                f"QUALIFICATION_PERFORMANCE {phase} cadence "
                + json.dumps(metrics["cadence"], sort_keys=True),
                flush=True,
            )
            faulthandler.dump_traceback_later(60, repeat=True, file=sys.stderr)
            paired_relay = vbus_owner(entry.runtime_data)
            paired_api = paired_relay.api
            paired_health = paired_api.parameter_transport_health() or {}
            paired_peer_before = (Peer.grants, Peer.reads, Peer.lookups)
            paired_service_cursor = paired_health.get("sessions", 0)
            paired_receipt_gaps = 0
            paired_service = {}
            paired_started = time.monotonic()

            def paired_progress():
                nonlocal paired_service_cursor, paired_receipt_gaps
                health = paired_api.parameter_transport_health() or {}
                rows = sorted(
                    (
                        row
                        for row in health.get("recent_sessions", ())
                        if type(row.get("attempt_id")) is int
                        and row["attempt_id"] > paired_service_cursor
                    ),
                    key=lambda row: row["attempt_id"],
                )
                for row in rows:
                    attempt_id = row["attempt_id"]
                    if attempt_id > paired_service_cursor + 1:
                        paired_receipt_gaps += attempt_id - paired_service_cursor - 1
                    record_priority_service(paired_service, row)
                    paired_service_cursor = attempt_id
                session_count = health.get("sessions", paired_service_cursor)
                if session_count > paired_service_cursor:
                    paired_receipt_gaps += session_count - paired_service_cursor
                    paired_service_cursor = session_count
                capture = entry.runtime_data.capture
                return {
                    "elapsed_seconds": round(time.monotonic() - paired_started, 1),
                    "last_update_success": paired_relay.last_update_success,
                    "coordinator_lock_locked": paired_relay._lock.locked(),
                    "peer_grants": Peer.grants - paired_peer_before[0],
                    "peer_reads": Peer.reads - paired_peer_before[1],
                    "peer_lookups": Peer.lookups - paired_peer_before[2],
                    "peer_owner_locked": Peer.owner.locked(),
                    "physical_grants": health.get("physical_grants", 0)
                    - paired_health.get("physical_grants", 0),
                    "healthy_grants": health.get("healthy_physical_grants", 0)
                    - paired_health.get("healthy_physical_grants", 0),
                    "occupied_seconds": round(
                        health.get("occupied_grant_seconds", 0)
                        - paired_health.get("occupied_grant_seconds", 0),
                        3,
                    ),
                    "failed_sessions": health.get("failed_sessions", 0)
                    - paired_health.get("failed_sessions", 0),
                    "release_failures": health.get("release_failures", 0)
                    - paired_health.get("release_failures", 0),
                    "release_recoveries": health.get("release_recoveries", 0)
                    - paired_health.get("release_recoveries", 0),
                    "read_resync_attempts": health.get("read_resync_attempts", 0)
                    - paired_health.get("read_resync_attempts", 0),
                    "read_resync_successes": health.get("read_resync_successes", 0)
                    - paired_health.get("read_resync_successes", 0),
                    "load_wait_remaining": round(paired_api.parameter_load_wait(), 3),
                    "cooldown_remaining": round(
                        paired_api.parameter_cooldown_remaining(), 3
                    ),
                    "physical_recovery_pending": health.get(
                        "physical_recovery_pending"
                    ),
                    "capture_status": getattr(capture, "status", None),
                    "capture_offset": getattr(capture, "offset", None),
                    "grant_service": priority_service_summary(
                        paired_service, paired_receipt_gaps
                    ),
                }

            task_trace = asyncio.create_task(
                trace_asyncio_tasks(
                    "NATIVE_PAIRED_ASYNC_TASKS", progress=paired_progress
                )
            )
            try:
                metrics["control_recovery"] = await paired_control_recovery(
                    hass, entry, registry, comparison_ids
                )
            finally:
                task_trace.cancel()
                await asyncio.gather(task_trace, return_exceptions=True)
                faulthandler.cancel_dump_traceback_later()
            print(
                f"QUALIFICATION_RECOVERY {phase} "
                + json.dumps(metrics["control_recovery"], sort_keys=True),
                flush=True,
            )
            if phase == "baseline":
                metrics_path.write_text(json.dumps(metrics), encoding="utf-8")
            else:
                assert not metrics["cadence"]["unrenewed"], metrics["cadence"]
                recovery = metrics["control_recovery"]
                assert recovery["failed_sessions"] == 3, recovery
                assert recovery["first_verified_seconds"] is not None, recovery
                assert recovery["cohort_verified_seconds"] is not None, recovery
                print(
                    "QUALIFICATION_PERFORMANCE comparison "
                    + json.dumps(
                        {
                            "baseline": prior,
                            "candidate": metrics,
                        }
                    ),
                    flush=True,
                )
        if phase == "baseline":
            baseline.write_text(json.dumps(identity), encoding="utf-8")
            await persisted_generic_lifecycle(
                hass, directory, phase, phase_started, create=True
            )
            assert Peer.writes == 0
            return
        assert json.loads(baseline.read_text(encoding="utf-8")) == identity
        if phase == "rollback":
            assert hass.states.get(em).attributes["options"] == [
                "Auto",
                "Off",
                "Min",
                "Max",
            ]
            # Verify persisted values as well as native identities on the
            # actual predecessor. A rollback must not replay candidate writes.
            assert Peer.settings[60] == 1 and Peer.settings[56] == 0
            for key, expected in (("display", "°F"), ("daylight", "off")):
                state = hass.states.get(identity[key])
                assert state and state.state == expected, (
                    key,
                    expected,
                    state,
                )
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == (0, 0, 0)
            return

        relay = vbus_owner(entry.runtime_data)
        select_state = hass.states.get(select)
        capability = relay.data.capabilities.get(SELECT_UID)
        select_diagnostics = {
            "phase": phase,
            "entity_state": select_state.as_dict() if select_state else None,
            "current_mode": capability.current_option if capability else None,
            "known_mode": (
                relay.data.known_relays[SELECT_UID].current_option
                if SELECT_UID in relay.data.known_relays
                else None
            ),
            "last_observation_at": relay.data.observation_times.get(SELECT_UID),
            "peer_mode": Peer.mode,
            "peer_raw_mode": Peer.settings.get(2019),
            "peer_writes": Peer.writes,
            "recent_relay_action": relay.last_relay_action,
            "transport": repr(relay.api.parameter_transport_health())[:1200],
        }
        if not select_state or select_state.state != "On":
            print(
                "NATIVE_UPGRADE_SELECT_STATE_MISMATCH "
                + json.dumps(select_diagnostics, default=str, sort_keys=True),
                flush=True,
            )
        assert select_state and select_state.state == "On", select_diagnostics
        assert hass.states.get(select).attributes["options"] == ["Auto", "Off", "On"]
        em = registry.async_get_entity_id("select", "deltasol", EM_UID)
        assert em and hass.states.get(em).state == "Auto"
        assert hass.states.get(em).attributes["options"] == [
            "Auto",
            "Off",
            "Min",
            "Max",
        ]
        assert (
            registry.async_get(em).device_id == registry.async_get(em_sensor).device_id
        )
        from homeassistant.helpers import device_registry as hardware_devices

        hardware = hardware_devices.async_get(hass)
        controller_device = hardware.async_get(registry.async_get(sensor).device_id)
        module_device = hardware.async_get(registry.async_get(em_sensor).device_id)
        (gateway,) = [
            device
            for device in hardware_devices.async_entries_for_config_entry(
                hardware, entry.entry_id
            )
            if ("deltasol", "gateway:isolated-gateway") in device.identifiers
        ]
        assert gateway and controller_device.via_device_id == gateway.id
        assert module_device.via_device_id == controller_device.id
        assert (
            "deltasol",
            "vbus:isolated-gateway/00/7112",
        ) in controller_device.identifiers
        assert (
            "deltasol",
            "vbus:isolated-gateway/00/6651",
        ) in module_device.identifiers
        assert Peer.writes == 0
        if phase == "upgrade":
            duplicate = ConfigEntry(
                version=1,
                minor_version=1,
                domain="deltasol",
                title="Duplicate gateway",
                data={**entry.data, "host": "localhost"},
                source="user",
                unique_id="duplicate-isolated-gateway",
                options=dict(entry.options),
                discovery_keys=MappingProxyType({}),
                subentries_data=None,
            )
            sessions_before = Peer.sessions
            transport_before = relay.api.parameter_transport_health()
            assert transport_before is not None
            await hass.config_entries.async_add(duplicate)
            await hass.async_block_till_done()
            assert duplicate.state == ConfigEntryState.SETUP_ERROR
            transport_after = relay.api.parameter_transport_health()
            assert Peer.sessions - sessions_before == (
                transport_after["tcp_connections"] - transport_before["tcp_connections"]
            )
            assert getattr(duplicate, "runtime_data", None) is None
            assert await hass.config_entries.async_remove(duplicate.entry_id)
            assert entry.state == ConfigEntryState.LOADED
        diagnostic = await async_get_config_entry_diagnostics(hass, entry)
        encoded = json.dumps(diagnostic)
        for secret in ("local-test", "http-test", "127.0.0.1", "isolated-gateway"):
            assert secret not in encoded
        assert diagnostic["telemetry"]["available"]
        access = diagnostic["parameter_access"]
        assert access["status"] == "supported"
        assert access["relays"]["R4"]["mode"] == "On"
        assert access["relays"]["R4"]["mode_value"] == 4
        assert access["relays"]["R1"]["writable_options"] == [
            "Auto",
            "Off",
            "Min",
            "Max",
        ]
        assert (
            sum(relay["status"] == "supported" for relay in access["relays"].values())
            == 10
        )
        assert access["relays"]["M1_R1"]["writable_options"] == [
            "Auto",
            "Off",
            "Min",
            "Max",
        ]
        assert access["relays"]["M2_R1"]["writable_options"] == []
        assert any(d["source_address"] == "0x6651" for d in access["devices"])
        flags = access["module_flags"]["M1"]
        assert flags["Modul1_Aktiviert"]["raw_value"] == 1
        assert flags["Modul1_Vorhanden"]["status"] == "read"
        assert Peer.writes == 0
        display = registry.async_get_entity_id(
            "select",
            "deltasol",
            "isolated-gateway_7112_TemperatureHysteresisSelector_configuration",
        )
        daylight = registry.async_get_entity_id(
            "switch",
            "deltasol",
            "isolated-gateway_7112_AutoSommerWinterzeit_configuration",
        )
        assert display and daylight
        assert (
            registry.async_get(display).device_id
            == registry.async_get(sensor).device_id
        )
        assert registry.async_get(display).entity_category == "config"
        for entity_id, index, expected in (
            (display, 60, "°F" if phase == "restart" else "°C"),
            (daylight, 56, "off" if phase == "restart" else "on"),
        ):
            state = hass.states.get(entity_id)
            owner = vbus_owner(entry.runtime_data)
            uid = registry.async_get(entity_id).unique_id
            assert state is not None and state.state == expected, {
                "phase": phase,
                "entity": entity_id,
                "expected": expected,
                "actual": state.state if state else None,
                "peer_raw": Peer.settings[index],
                "live": uid in owner.data.configuration,
                "quality": owner.data.property_quality(uid),
                "control_recovery": getattr(owner, "_control_recovery", False),
                "transport": owner.api.parameter_transport_health(),
            }
        assert (
            diagnostic["configuration_controls"]["TemperatureHysteresisSelector"][
                "write_access"
            ]
            == "profile_verified"
        )
        assert Peer.saves == 0

        expected_config_count = len(qualification_names)
        button = registry.async_get_entity_id(
            "button", "deltasol", f"{entry.entry_id}_configuration_discovery"
        )
        assert button
        progress = registry.async_get_entity_id(
            "sensor", "deltasol", f"{entry.entry_id}_configuration_discovery_status"
        )
        expected_status = "complete" if phase == "upgrade" else "not_started"
        assert progress and hass.states.get(progress).state == expected_status
        percent = registry.async_get_entity_id(
            "sensor", "deltasol", f"{entry.entry_id}_configuration_discovery_progress"
        )
        assert percent and float(hass.states.get(percent).state) == (
            100 if phase == "upgrade" else 0
        )
        assert hass.states.get(percent).attributes["unit_of_measurement"] == "%"
        assert (
            registry.async_get(percent).device_id
            == registry.async_get(progress).device_id
        )
        for entity_id in (button, progress, percent):
            assert registry.async_get(entity_id).entity_category == "diagnostic"
        assert diagnostic["configuration_discovery"]["status"] == expected_status
        if phase == "restart":
            assert (
                diagnostic["configuration_discovery"]["checkpoint_error"]
                == "checkpoint_catalogue_unavailable"
            )
        with (
            nullcontext()
            if phase == "restart"
            else patch("custom_components.deltasol.load_catalog", return_value=fixture)
        ):
            if phase == "restart":
                # Restore through the real local archive loader, not a mock.
                assert await reload_entry()
                await await_parameter_start(entry)
                resumed = entry.runtime_data.capture
                marker = json.loads(
                    (directory / "qualification-active.json").read_text(
                        encoding="utf-8"
                    )
                )
                assert resumed.started_at == marker["started_at"]
                assert resumed.offset >= marker["offset"]
                if entry.runtime_data.capture_task:
                    await entry.runtime_data.capture_task
                assert resumed.status == "complete"
                assert resumed.offset == expected_config_count
                assert resumed.catalog.matches(ADDRESS, CHANGESET)
                assert {d.name for d in resumed.candidates} == qualification_names
                assert_weekly_evidence(
                    await async_get_config_entry_diagnostics(hass, entry)
                )
                assert float(hass.states.get(percent).state) == 100
                assert Peer.writes == 0
                assert Peer.saves == 0
                assert Peer.settings[60] == 1 and Peer.settings[56] == 0
                # Startup/resume above used production pacing; these checks
                # exercise persisted values and alternative semantic variants.
                accelerate_semantics()
                await observed(
                    "restart native refresh",
                    refresh_external_inventory(vbus_owner(entry.runtime_data)),
                )
                await hass.async_block_till_done()
                for name, kind, value in (
                    ("Anlage_Wf1_Mischer_dtIntervall", "number", 5),
                    ("Heizung_Heizkreis1_Heizkurve", "number", 1.5),
                    ("Heizung_Heizkreis1_MischerIntervall", "number", 6),
                    ("Anlage_Wf1_Mischer_TZiel", "number", 158),
                    ("Display_Invertiert", "switch", "on"),
                    ("SDKarte_Logging_Intervall", "number", 120),
                    ("SDKarte_Logging_Methode", "select", "Cyclic (overwrite oldest)"),
                    ("Heizung_Heizkreis1_Kuehlung_Aussen_TAussen", "number", 86),
                    ("Heizung_Heizkreis1_Kuehlung_Kuehlsystem_TVorlauf", "number", 50),
                    ("Heizung_Heizkreis1_Mischer_dTEin", "number", 4),
                    ("Heizung_Heizkreis1_Mischer_dTAus", "number", 2.4),
                    ("Heizung_RelaisAnforderung1_Mindestlaufzeit_tMin", "number", 15),
                    ("Heizung_RelaisAnforderung1_Ausgang_dTSollVorlauf", "number", 14),
                    (
                        "Heizung_RelaisAnforderung1_Ausgang_Vorlauf_dTHysterese",
                        "number",
                        3,
                    ),
                    (
                        "Heizung_RelaisAnforderung1_Ausgang_Vorlauf_dVKorrektur",
                        "number",
                        0.2,
                    ),
                    (
                        "Heizung_RelaisAnforderung1_Ausgang_Vorlauf_dtIntervall",
                        "number",
                        35,
                    ),
                    ("Anlage_Wf5_Funktionsblock_dtMindestausschaltzeit", "number", 75),
                    ("Heizung_Heizkreis1_Betriebsart", "select", "Day"),
                    ("Heizung_Heizkreis1_Nachheizung_dTEin", "number", -9),
                    ("Heizung_Heizkreis1_Nachheizung_dTAus", "number", 12),
                    ("Heizung_Heizkreis1_Nachheizung_tFruehstart", "number", 90),
                    ("Heizung_Heizkreis1_Nachheizung_tBlockierung", "number", 45),
                    ("Heizung_Heizkreis1_Kuehlung_Timer_tEin", "number", 555),
                    ("Heizung_Heizkreis1_Kuehlung_Timer_tAus", "number", 1215),
                    ("Anlage_WTUmwaelzpumpe_SollDrehzahl", "number", 50),
                    ("Anlage_WTUmwaelzpumpe_Nachlaufzeit", "number", 30),
                    ("Anlage_WTUmwaelzpumpe_RuhemodusDauer", "number", 12.5),
                    ("Heizung_RelaisPumpe1_Anlauf_dtAnlauf", "number", 75),
                    ("Heizung_RelaisPumpe1_Nachlauf_TNachlauf", "number", 140),
                    ("Heizung_Heizkreis1_TSommerTag", "number", 86),
                    ("Heizung_Heizkreis1_TSommerNacht", "number", 50),
                    ("Heizung_Heizkreis1_tSommerTagEin", "number", 555),
                    ("Heizung_Heizkreis1_tSommerTagAus", "number", 1275),
                    ("Heizung_Heizkreis1_Raumthermostat1_dTAbsenkung", "number", 12),
                    ("Urlaubsfunktion_Tage", "number", 0),
                    ("Wmz1_OAlternativAnzeige", "switch", "on"),
                    ("Wmz1_AlternativAnzeigeEinheit", "select", "Gas"),
                    ("Wmz1_AlternativAnzeigeFaktor", "number", 0.5000001),
                    ("Relais_Modul1_R1_MinDrehzahl", "number", 40),
                    ("Relais_Modul1_R1_MaxDrehzahl", "number", 70),
                    ("Anlage_Wf2_Feststoffkessel_dTEin", "number", 14),
                    ("Relais_Regler_R1_MinDrehzahl", "number", 40),
                    ("Relais_Regler_R1_MaxDrehzahl", "number", 70),
                    ("Anlage_Wf2_Feststoffkessel_TMin", "number", 158),
                    ("Anlage_Wf2_Feststoffkessel_TMax", "number", 194),
                    ("Solar_Sp1_dTein", "number", 14),
                    ("Solar_Sp1_Vorrang", "number", 2),
                    ("Solar_Spreizladung_dTDifferenz", "number", 70),
                    ("Anlage_Wf6_Waermeaustausch_HMinMax", "number", 5),
                    ("Heizung_Wf1_Zirkulation_TEin", "number", 122),
                    ("Solar_Pendelpause", "number", 3),
                    ("Solar_Umwaelzzeit", "number", 20),
                    ("Solar_Pausendrehzahl", "number", 40),
                    ("Solar_Pumpenverzoegerung", "number", 25),
                    ("Solar_OPausendrehzahl", "switch", "on"),
                    ("Solar_OPumpenverzoegerung", "switch", "on"),
                    ("Solar_OSpreizladung", "switch", "on"),
                    ("Anlage_Wf8_OSchaltuhr", "switch", "on"),
                    ("Anlage_Wf5_Funktionsblock_OThermostat1", "switch", "on"),
                    ("Anlage_Wf5_Funktionsblock_OThermostat2", "switch", "on"),
                    ("Anlage_Wf5_Funktionsblock_ODifferenz", "switch", "on"),
                    ("Anlage_Wf2_Feststoffkessel_OZieltemperatur", "switch", "on"),
                    ("Heizung_Wf3_BwVorerwaermung_ODifferenz", "switch", "on"),
                    ("Anlage_Wf7_Ruecklaufanhebung_OSommerAus", "switch", "on"),
                    ("Heizung_Heizkreis1_OHeizgrenze", "switch", "on"),
                    ("Heizung_Heizkreis1_Heizgrenze", "select", "Day/Night"),
                    ("Heizung_Heizkreis1_OEnergiesparbetrieb", "switch", "on"),
                    ("Heizung_Heizkreis1_OUrlaub", "switch", "on"),
                    ("Solar_Wf1_ExtWT_OZieltemperatur", "switch", "on"),
                    ("Anlage_WTUmwaelzpumpe_ONachlauf", "switch", "on"),
                    ("Anlage_WTUmwaelzpumpe_ORuhemodus", "switch", "on"),
                    ("Heizung_Wf2_ThBwErwaermung_ONachlaufzeit", "switch", "on"),
                    ("Heizung_Wf2_ThBwErwaermung_Nachlaufzeit", "number", 4),
                    ("Anlage_Wf3_RLBeimischung_dTEin", "number", 11),
                    ("Anlage_Wf3_RLBeimischung_dTSoll", "number", -20),
                    ("Anlage_Wf3_RLBeimischung_Mischerlaufzeit", "number", 120),
                    ("Anlage_Wf3_RLBeimischung_Mischerstellzeit", "number", 5),
                    ("Solar_Wf1_Bypass_dTein", "number", 14),
                    ("Solar_Wf1_CsBypass_Einstrahlung", "number", 250),
                    ("Solar_Wf1_CsBypass_Verzoegerung", "number", 150),
                    ("Solar_Wf1_Zieltemperatur_Zieltemperatur", "number", 158),
                    ("Solar_Wf1_Zieltemperatur_Anstieg", "number", 6),
                    ("Solar_Wf1_Roehrenkollektor_tBeginn", "number", 390),
                    ("Solar_Wf1_Roehrenkollektor_tEnde", "number", 450),
                    ("Solar_Wf1_Roehrenkollektor_Laufzeit", "number", 40),
                    ("Solar_Wf1_Roehrenkollektor_Pausezeit", "number", 12),
                    ("Solar_Wf1_ExtWT_Nachlaufzeit", "number", 4),
                    ("Solar_Wf1_ExtWT_Mindestlaufzeit", "number", 5),
                    ("Solar_Wf1_ExtWT_dTein", "number", 14),
                    ("Solar_Wf1_ExtWT_dTaus", "number", 10),
                    ("Solar_Wf1_ExtWT_ZieltemperaturSekundaer", "number", 140),
                    ("Solar_Wf1_ExtWT_dTAnstieg", "number", 6),
                    (
                        "Wsu1_Schaltuhr_Woche_TagMo_Daten",
                        "text",
                        "08:30-10:00, 18:00-20:00",
                    ),
                ):
                    entity = registry.async_get_entity_id(
                        kind, "deltasol", f"isolated-gateway_7112_{name}_configuration"
                    )
                    assert entity
                    observed = hass.states.get(entity).state
                    assert (float(observed) if kind == "number" else observed) == value
                Peer.extra_values[14075] = 1
                await refresh_external_inventory(vbus_owner(entry.runtime_data), 14075)
                await hass.async_block_till_done()
                for suffix, value in (
                    ("TAussen1", 68),
                    ("TVorlauf1", 50),
                    ("TAussen2", 86),
                    ("TVorlauf2", 68),
                ):
                    name = "Heizung_Heizkreis1_Kuehlung_Kuehlsystem_" + suffix
                    target = registry.async_get_entity_id(
                        "number",
                        "deltasol",
                        f"isolated-gateway_7112_{name}_configuration",
                    )
                    assert target and float(hass.states.get(target).state) == value
                Peer.extra_values[14075] = 0
                for mode, expected in (
                    (
                        3,
                        (
                            ("Gerade_TAussen1", "number", 32),
                            ("Gerade_TAussen2", "number", 32),
                            ("Gerade_TVorlauf1", "number", 122),
                            ("Gerade_TVorlauf2", "number", 158),
                        ),
                    ),
                    (
                        4,
                        (
                            ("Raum_TStart", "number", 122),
                            ("Raumeinfluss_Abweichung", "select", "Maximum"),
                        ),
                    ),
                    (5, (("Raumeinfluss_Faktor", "number", 7),)),
                ):
                    Peer.extra_values[13978] = mode
                    await refresh_external_inventory(
                        vbus_owner(entry.runtime_data), 14075, 13978
                    )
                    await hass.async_block_till_done()
                    for suffix, kind, value in expected:
                        name = "Heizung_Heizkreis1_Heizsystem_" + suffix
                        entity = registry.async_get_entity_id(
                            kind,
                            "deltasol",
                            f"isolated-gateway_7112_{name}_configuration",
                        )
                        assert entity
                        observed = hass.states.get(entity).state
                        assert (
                            float(observed) if kind == "number" else observed
                        ) == value
                Peer.extra_values[13978] = 1
                assert Peer.saves == 0
                assert hass.states.get(display).state == "°F"
                assert hass.states.get(daylight).state == "off"
                assert em == json.loads(
                    (directory / "qualification-select.json").read_text(
                        encoding="utf-8"
                    )
                )
                return
            # Start with verified identity, then reject credentials inside
            # the actual capture grant, not a racing background refresh.
            relay = vbus_owner(entry.runtime_data)
            api = relay.api
            read_capture_batch = api.read_configuration_batch

            def deny_capture_batch(*args, **kwargs):
                Peer.deny = True
                return read_capture_batch(*args, **kwargs)

            try:
                with patch.object(
                    api, "read_configuration_batch", new=deny_capture_batch
                ):
                    await hass.services.async_call(
                        "button", "press", {"entity_id": button}, blocking=True
                    )
                    await entry.runtime_data.capture_task
                # Prove both lifecycle and stale data semantics after a real
                # failed operational refresh. Never restore write authority.
                make_relay_observations_due(relay)
                await relay.async_refresh()
                assert not relay.last_update_success
                diagnostic = await async_get_config_entry_diagnostics(hass, entry)
                capture = diagnostic["configuration_discovery"]
                assert capture["status"] == "stale", capture
                assert capture["capture_status"] == "incomplete", capture
                assert capture["error"] == "authentication"
                assert capture["retry_count"] == 0
                assert diagnostic["parameter_access"]["status"] == "unavailable"
                assert hass.states.get(progress).state == "incomplete"
                assert capture["scanned_count"] == 0
                assert float(hass.states.get(percent).state) == 0
                assert hass.states.get(select).state == "unavailable"
                assert Peer.writes == 0
                runtime = entry.runtime_data
                blocked_capture = runtime.capture
                assert runtime.resume_on_load
                assert blocked_capture.authentication_blocked
            finally:
                Peer.deny = False
            # Recovery of access is independently verified by the normal
            # coordinator; Discovery never replays rejected credentials.
            Peer.drop_discovery_response = True
            await relay.async_refresh()
            assert relay.last_update_success
            assert hass.states.get(select).state == "On"
            async with asyncio.timeout(60):
                while blocked_capture.status != "complete":
                    await asyncio.sleep(0.1)
                await runtime.capture_task
            assert runtime.capture is blocked_capture
            assert not runtime.resume_on_load
            # Baseline and rollback have already returned above.
            resilient = hasattr(runtime.capture, "retry_count")
            assert resilient, "Candidate must implement automatic Discovery recovery"
            print("ISOLATED_HA authentication auto-recovery PASS", flush=True)
            capture = (await async_get_config_entry_diagnostics(hass, entry))[
                "configuration_discovery"
            ]
            assert capture["status"] == "complete", capture
            assert capture["scanned_count"] == 3
            if resilient:
                assert capture["retry_count"] == 1
                assert capture["consecutive_failures"] == 0
                assert capture["last_failure"]["phase"] == "response"
                assert capture["last_failure"]["reference_index"] == 123
                assert not Peer.drop_discovery_response
            assert capture["parameters"]["Schema"]["decoded_value"] == 1
            assert capture["parameters"]["Missing"]["status"] == "not_resolved"
            assert "Password" not in capture["parameters"]
            assert "Bedienercode" not in capture["parameters"]
            assert "metadata" not in capture["parameters"]["Missing"]
            assert hass.states.get(progress).state == "complete"
            assert hass.states.get(progress).attributes["progress_percent"] == 100
            assert float(hass.states.get(percent).state) == 100
            attrs = hass.states.get(progress).attributes
            assert attrs["read_count"] == 2
            assert attrs["not_resolved_count"] == 1
            assert attrs["remaining_count"] == 0
            assert attrs["last_error"] is None
            assert attrs["started_at"] and attrs["finished_at"]
            assert capture["summary"]["progress_percent"] == 100
            assert Peer.writes == 0
            # Sustained retry-cap recovery is exercised by the exact-head
            # developer gate. Here retain the packaged capture/readback and
            # restart lifecycle rather than repeating that fault-injection test.
            Peer.mode = 2
            await hass.services.async_call(
                "button", "press", {"entity_id": button}, blocking=True
            )
            await entry.runtime_data.capture_task
            capture = (await async_get_config_entry_diagnostics(hass, entry))[
                "configuration_discovery"
            ]
            change = capture["comparison"]["changes"]["Relais_Regler_R4_Handbetrieb"]
            assert change["after_raw"] == 2
            assert Peer.writes == 0
            Peer.mode = 4
            # Native storage must preserve the completed inventory and comparison
            # across a real config-entry unload/reload, without another scan.
            assert await reload_entry()
            await observed(
                "completed capture parameter startup", await_parameter_start(entry)
            )
            await observed(
                "completed capture HA task drain", hass.async_block_till_done()
            )
            assert entry.runtime_data.capture.status == "complete"
            assert entry.runtime_data.capture_task is None
            restored = (
                await observed(
                    "completed capture diagnostics",
                    async_get_config_entry_diagnostics(hass, entry),
                )
            )["configuration_discovery"]
            assert restored["scanned_count"] == 3
            assert restored["summary"]["progress_percent"] == 100
            assert (
                restored["comparison"]["changes"]["Relais_Regler_R4_Handbetrieb"][
                    "after_raw"
                ]
                == 2
            )
            assert (
                registry.async_get_entity_id(
                    "sensor",
                    "deltasol",
                    f"{entry.entry_id}_configuration_discovery_progress",
                )
                == percent
            )
            assert float(hass.states.get(percent).state) == 100
            assert Peer.writes == 0
        if resilient:
            health = entry.runtime_data.coordinator.api.parameter_transport_health()
            before = health["read_resync_successes"]
            sessions = Peer.sessions
            await observed(
                "fresh connection response recovery after confirmed release",
                await_relay_response_fault(
                    vbus_owner(entry.runtime_data),
                    "silence_relay_response",
                    expected_resync=before + 1,
                ),
            )
            assert not Peer.silence_relay_response
            assert vbus_owner(entry.runtime_data).last_update_success
            assert Peer.sessions >= sessions + 1
            health = entry.runtime_data.coordinator.api.parameter_transport_health()
            assert health["read_resync_successes"] == before + 1
            assert Peer.writes == 0
            relay = vbus_owner(entry.runtime_data)
            expected = operational_ids(relay.data)
            await observed(
                "reconnect response recovery",
                await_relay_response_fault(relay, "drop_relay_response"),
            )
            await await_native_control_recovery(relay, expected)
            assert not Peer.drop_relay_response
            assert vbus_owner(entry.runtime_data).last_update_success
            assert hass.states.get(select).state == "On"
            assert hass.states.get(em).state == "Auto"
            assert Peer.writes == 0
        select_file = directory / "qualification-select.json"
        if phase == "restart":
            assert em == json.loads(select_file.read_text(encoding="utf-8"))
            return
        select_file.write_text(json.dumps(em), encoding="utf-8")
        # This block proves native values and readback, not idle pacing.
        # Restore production pacing before the held-offer lifecycle test.
        accelerate_semantics()
        relay = vbus_owner(entry.runtime_data)

        async def module_presence_fallback():
            previous = relay.data.observation_times[EM_UID]
            lookups = Peer.unresolved_presence_lookups
            Peer.presence_lookup = False
            # Explicit recovery/settings work may precede the due relay scope.
            # A successful unrelated grant is not fresh registration evidence.
            make_relay_observations_due(relay)
            try:
                await refresh_external_inventory(relay)
                while (
                    Peer.unresolved_presence_lookups == lookups
                    or not relay.data.observation_times.get(EM_UID)
                    or relay.data.observation_times[EM_UID] <= previous
                ):
                    await asyncio.sleep(0.1)
            finally:
                print(
                    "ISOLATED_HA module registration evidence "
                    f"unresolved_lookups={Peer.unresolved_presence_lookups - lookups} "
                    f"previous={previous} "
                    f"observed={relay.data.observation_times.get(EM_UID)} "
                    f"flags={relay.data.module_flags.get('M1')} "
                    f"native={hass.states.get(em)}",
                    flush=True,
                )
            flags = relay.data.module_flags["M1"]
            assert flags["Modul1_Vorhanden"].status == "not_resolved", flags
            assert flags["Modul1_Aktiviert"].value == 1, flags
            capability = relay.data.capabilities[EM_UID]
            assert capability.registration_source == "activation_and_observed_module"
            assert hass.states.get(em).state == "Auto"
            assert (
                hass.states.get(em).attributes["registration_source"]
                == capability.registration_source
            )

        await observed("module presence fallback", module_presence_fallback())

        async def set_mode(entity_id, option):
            assert entity_id, option
            try:
                await observed(
                    f"native select {entity_id}",
                    hass.services.async_call(
                        "select",
                        "select_option",
                        {"entity_id": entity_id, "option": option},
                        blocking=True,
                    ),
                )
            except HomeAssistantError:
                if entity_id == select:
                    target = relay.data.command_binding(SELECT_UID)
                    print(
                        "ISOLATED_HA failed native select recovery "
                        f"option={option} "
                        f"pending_relays={sorted(relay._pending_relay_recovery)} "
                        f"pending_names={sorted(relay._pending_names)} "
                        f"pending_weekly={sorted(relay._pending_weekly_owners)} "
                        f"last_observation={relay.data.last_observation(SELECT_UID)} "
                        f"binding={target} "
                        f"command_pending={relay._command_recovery_pending(SELECT_UID, target) if target else None}",
                        flush=True,
                    )
                raise
            assert hass.states.get(entity_id).state == option

        # Both actions use the independent peer's 0x0400 persistence path.
        await set_mode(display, "°F")
        assert Peer.saves == 1 and Peer.settings[60] == 1
        assert hass.states.get(display).state == "°F"
        await set_mode(display, "°F")
        assert Peer.saves == 1
        await observed(
            "native daylight setting",
            hass.services.async_call(
                "switch", "turn_off", {"entity_id": daylight}, blocking=True
            ),
        )
        assert Peer.saves == 2 and Peer.settings[56] == 0
        assert hass.states.get(daylight).state == "off"
        assert Peer.writes == 0
        Peer.release_offer_after_write = True
        try:
            for option, expected in (("Off", 0), ("On", 4), ("Auto", 2)):
                await set_mode(select, option)
                assert Peer.mode == expected
                assert hass.states.get(select).state == option
                assert hass.states.get(em).state == "Auto"
            for option, expected in (("Min", 1), ("Max", 3), ("Off", 0), ("Auto", 2)):
                await set_mode(em, option)
                assert Peer.em_mode == expected
                assert Peer.mode == 2
                assert hass.states.get(em).state == option
                assert hass.states.get(select).state == "Auto"
            assert Peer.release_offer_count == 7
            assert Peer.redundant_release_commands == 0
        finally:
            Peer.release_offer_after_write = False
        assert Peer.writes == 7
        try:
            await set_mode(em, "On")
        except (HomeAssistantError, ValueError):
            pass
        else:
            raise AssertionError("Unsupported mode accepted")
        assert Peer.writes == 7

        telemetry = entry.runtime_data.coordinator
        initial_inventory = telemetry.observed_inventory
        assert telemetry.observed_inventory is initial_inventory
        assert any(device.address == 0x6651 for device in initial_inventory)
        Peer.em_present = False
        attempts = Peer.absent_em_write_attempts
        try:
            await set_mode(em, "Off")
        except HomeAssistantError:
            pass
        else:
            raise AssertionError("Missing EM accepted")
        assert Peer.writes == 7
        assert Peer.absent_em_write_attempts == attempts
        assert hass.states.get(em).state == "unavailable"
        assert hass.states.get(select).state == "Auto"
        assert telemetry.observed_inventory is not initial_inventory
        assert all(device.address != 0x6651 for device in telemetry.observed_inventory)
        Peer.em_present = True
        semantic_pacing.close()
        phase_checkpoint("native relay and setting semantics PASS")
        with patch("custom_components.deltasol.load_catalog", return_value=fixture):
            await native_reload_while_startup_waits(hass, entry, sensor, reload_entry)
            assert float(hass.states.get(sensor).state) == 42
            assert Peer.writes == 7
        await hass.async_block_till_done()
        assert registry.async_get_entity_id("select", "deltasol", EM_UID) == em
        assert hass.states.get(em).state == "Auto"

        await rejected_authentication_action(hass, entry, select, sensor)
        assert Peer.writes == 7
        with patch("custom_components.deltasol.load_catalog", return_value=fixture):
            assert await reload_entry()
            await await_parameter_start(entry)
        await hass.async_block_till_done()
        assert entry.state == ConfigEntryState.LOADED
        assert registry.async_get_entity_id("select", "deltasol", SELECT_UID) == select
        assert hass.states.get(select).state == "unavailable"
        assert float(hass.states.get(sensor).state) == 42
        snapshot = vbus_owner(entry.runtime_data).data
        assert not snapshot.capabilities and not snapshot.configuration
        assert SELECT_UID in snapshot.known_relays
        assert Peer.writes == 7
        Peer.deny = False
        with patch("custom_components.deltasol.load_catalog", return_value=fixture):
            assert await reload_entry()
            await await_parameter_start(entry)
        await hass.async_block_till_done()
        assert registry.async_get_entity_id("select", "deltasol", SELECT_UID) == select
        assert hass.states.get(select).state == "Auto"
        assert float(hass.states.get(sensor).state) == 42
        assert Peer.writes == 7
        assert Peer.saves == 2

        # Restart while both channels are unavailable. Restore known
        # entities, never live authority; recovery needs no reload.
        Peer.deny_http = Peer.deny = True
        sessions = Peer.sessions
        try:
            with patch("custom_components.deltasol.load_catalog", return_value=fixture):
                assert await reload_entry()
                await await_parameter_start(entry)
            await hass.async_block_till_done()
            assert entry.state == ConfigEntryState.LOADED
            assert (
                registry.async_get_entity_id("select", "deltasol", SELECT_UID) == select
            )
            assert float(hass.states.get(sensor).state) == 42
            assert hass.states.get(sensor).attributes["freshness"] == "stale_last_known"
            assert hass.states.get(select).state == "unavailable"
            assert Peer.sessions == sessions
            assert Peer.writes == 7
        finally:
            Peer.deny_http = Peer.deny = False
        runtime = entry.runtime_data
        # Replacement at the same endpoint cannot inherit the prior identity.
        Peer.gateway_serial = "replacement-gateway"
        try:
            await runtime.coordinator.async_refresh()
            assert not runtime.coordinator.last_update_success
            assert float(hass.states.get(sensor).state) == 42
            assert hass.states.get(sensor).attributes["freshness"] == "stale_last_known"
            assert hass.states.get(select).state == "unavailable"
        finally:
            Peer.gateway_serial = "isolated-gateway"
        with patch("custom_components.deltasol.load_catalog", return_value=fixture):
            await runtime.coordinator.async_refresh()
            await vbus_owner(runtime).async_refresh()
            await hass.async_block_till_done()
        assert entry.runtime_data is runtime
        assert hass.states.get(select).state == "Auto"
        assert float(hass.states.get(sensor).state) == 42
        assert Peer.writes == 7 and Peer.saves == 2

        relay = vbus_owner(runtime)
        select_capability = relay.data.command_binding(SELECT_UID)
        print(
            "ISOLATED_HA pre-soak command recovery "
            f"pending_relays={sorted(relay._pending_relay_recovery)} "
            f"pending_names={sorted(relay._pending_names)} "
            f"pending_weekly={sorted(relay._pending_weekly_owners)} "
            f"select_observation={relay.data.last_observation(SELECT_UID)} "
            f"select_pending={relay._command_recovery_pending(SELECT_UID, select_capability) if select_capability else None}",
            flush=True,
        )
        phase_checkpoint("offline restart and identity recovery PASS")
        # Exercise real 16-item batches across 200+ independent TCP sessions.
        # Accelerate only pacing here; earlier and later lifecycle tests use
        # production delays and real socket timeout behavior.
        soak_definitions = tuple(
            Definition(f"Soak{n}", 30000 + n, "volatile", None, {}) for n in range(3200)
        )
        soak_lookups = {semantic_hash(f"Soak{n}"): 30000 + n for n in range(0, 3200, 2)}
        soak_values = {30000 + n: n for n in range(0, 3200, 2)}
        # A discovery stress fixture must not overwrite native BX Plus
        # settings, function selectors or timer references. Restore the peer
        # dictionaries after the soak, even when an assertion fails.
        assert not soak_lookups.keys() & Peer.extra_lookups.keys()
        assert not soak_values.keys() & (
            Peer.extra_values.keys() | Peer.settings.keys() | Peer.weekly_words.keys()
        )
        native_lookups = dict(Peer.extra_lookups)
        native_values = dict(Peer.extra_values)
        soak = Catalog("isolated-soak", soak_definitions)
        sessions_before = Peer.sessions
        with (
            patch.dict(Peer.extra_lookups, soak_lookups),
            patch.dict(Peer.extra_values, soak_values),
            patch("custom_components.deltasol.load_catalog", return_value=soak),
            patch("custom_components.deltasol.DISCOVERY_BATCH_GAP_SECONDS", 0.02),
            patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 0.05),
        ):
            Peer.offer_waiting.clear()
            Peer.offer_release.clear()
            Peer.soak_held_grant = Peer.soak_failed_grant = None
            Peer.soak_hold_expired = False
            Peer.soak_hold_lookup = semantic_hash("Soak0")
            press = asyncio.create_task(
                hass.services.async_call(
                    "button", "press", {"entity_id": button}, blocking=True
                )
            )
            action = None
            try:
                # The native button can finish independently of Discovery.
                # Never consume a shared HA executor worker waiting for its
                # wire event, or proceed from a stale/expired notification.
                async with asyncio.timeout(10):
                    while not Peer.offer_waiting.is_set():
                        if press.done():
                            press.result()
                        await asyncio.sleep(0.01)
                assert Peer.owner.locked() and not Peer.soak_hold_expired
                assert Peer.soak_held_grant is not None
                phase_checkpoint(f"Discovery wire grant {Peer.soak_held_grant} held")
                action = asyncio.create_task(set_mode(select, "Auto"))
                await asyncio.sleep(0.1)
                assert not action.done()
                assert Peer.owner.locked() and not Peer.soak_hold_expired
            finally:
                Peer.soak_hold_lookup = None
                Peer.offer_release.set()
            await press
            await asyncio.wait_for(action, timeout=15)
            assert not Peer.soak_hold_expired
            assert Peer.soak_failed_grant == Peer.soak_held_grant
            phase_checkpoint(f"Discovery release fault grant {Peer.soak_failed_grant}")
            capture = entry.runtime_data.capture
            assert capture.offset < 3200
            await entry.runtime_data.capture_task
            assert capture.status == "complete" and capture.offset == 3200
            assert capture.summary()["read_count"] == 1600
            assert capture.summary()["not_resolved_count"] == 1600
            assert Peer.sessions - sessions_before >= 201
            assert capture.retry_count >= 1
            assert capture.last_failure["phase"] == "release"
            assert Peer.writes == 7 and Peer.saves == 2
            assert hass.states.get(select).state == "Auto"
            assert float(hass.states.get(sensor).state) == 42

        phase_checkpoint("3200-parameter discovery soak PASS")
        assert Peer.extra_lookups == native_lookups
        assert Peer.extra_values == native_values
        assert Peer.extra_values[11266] == 4  # native circulation function
        assert Peer.extra_values[11346] == 2  # allocated timer reference

        # Release loss, late unrelated traffic and repeated acquisition
        # failures are exercised through the actual coordinator, not mocks.
        relay = vbus_owner(entry.runtime_data)
        await native_transport_fault_recovery(relay)
        assert relay.last_update_success
        health = (await async_get_config_entry_diagnostics(hass, entry))[
            "parameter_access"
        ]["transport"]
        assert health["release_failures"] >= 1
        assert health["other_live_packets"] >= 1
        assert health["failure_counts"]["bus_acquisition"] >= 1
        assert health["consecutive_transport_failures"] == 0
        assert Peer.writes == 7 and Peer.saves == 2
        assert float(hass.states.get(sensor).state) == 42

        phase_checkpoint("transport fault recovery PASS")

        # A real native action must take its turn before the next Discovery
        # batch. Hold the independent peer's first offer, queue two actions,
        # then allow that batch to finish. No second bus or optimistic state.
        with (
            patch("custom_components.deltasol.load_catalog", return_value=fixture),
            patch("custom_components.deltasol.discovery.BATCH_SIZE", 1),
        ):
            Peer.events.clear()
            active = await start_held_capture(hass, entry, button)
            try:
                assert SELECT_UID in relay.data.capabilities, sorted(
                    relay.data.capabilities
                )
                assert registry.async_get(display).unique_id in relay.data.configuration
                assert relay.last_update_success
                assert relay.telemetry.last_update_success
            except AssertionError:
                Peer.offer_release.set()
                raise
            relay_action = asyncio.create_task(
                hass.services.async_call(
                    "select",
                    "select_option",
                    {"entity_id": select, "option": "Off"},
                    blocking=True,
                )
            )
            config_action = asyncio.create_task(
                hass.services.async_call(
                    "select",
                    "select_option",
                    {"entity_id": display, "option": "°C"},
                    blocking=True,
                )
            )
            try:
                await asyncio.sleep(0.1)
                assert not relay_action.done() and not config_action.done()
            finally:
                Peer.offer_release.set()
            await observed(
                "foreground concurrent actions",
                asyncio.gather(relay_action, config_action),
            )
            await observed(
                "foreground capture completion", entry.runtime_data.capture_task
            )
            assert active.status == "complete" and active.offset == 3
            assert Peer.events.index("relay_write") < Peer.events.index("missing")
            assert Peer.events.index("save") < Peer.events.index("missing")
            assert hass.states.get(select).state == "Off"
            assert hass.states.get(display).state == "°C"
            assert Peer.mode == 0 and Peer.settings[60] == 0

            phase_checkpoint("foreground contention PASS")
            # An intentional pause must survive a reload without auto-start.
            active = await start_held_capture(hass, entry, button)
            started_at = active.started_at
            try:
                await hass.services.async_call(
                    "button", "press", {"entity_id": button}, blocking=True
                )
            finally:
                Peer.offer_release.set()
            await observed("capture pause", entry.runtime_data.capture_task)
            assert active.status == "paused" and 0 < active.offset < 3
            assert await observed("paused capture reload", reload_entry())
            await observed("paused capture startup", await_parameter_start(entry))
            paused = entry.runtime_data.capture
            assert paused.started_at == started_at and paused.offset == active.offset
            assert paused.status == "paused"
            assert entry.runtime_data.capture_task is None
            assert entry.runtime_data.auto_start_task is None
            await hass.services.async_call(
                "button", "press", {"entity_id": button}, blocking=True
            )
            await observed("paused capture resume", entry.runtime_data.capture_task)
            assert paused.status == "complete" and paused.offset == 3

            phase_checkpoint("paused capture reload PASS")
            await native_active_capture_reload(hass, entry, registry, button)

        # The migrated owner's dashboard is still disabled here. Keep the
        # complete native recovery journey independent of optional panel setup.
        await native_failed_action_recovery(hass, entry, registry)
        assert Peer.mode == 2 and Peer.settings[60] == 1
        assert Peer.saves == 4

        phase_checkpoint("capture lifecycle PASS")
        # Commit genuine HA and independent peer state before the next
        # bounded process. Never replay the startup and capture journeys.
        await save_upgrade_boundary("upgrade-native")
    finally:
        semantic_pacing.close()
        try:
            if not stopped:
                await hass.async_stop(force=True)
        finally:
            candidate_filter.__exit__(None, None, None)


async def independent_inventory_recovery(hass, entry):
    """Discover installed controls without a compatible historical capture."""
    runtime = entry.runtime_data
    relay = vbus_owner(runtime)
    before = (Peer.writes, Peer.saves)
    assert runtime.capture is None
    assert runtime.rejected_capture is not None
    # Wait for the existing HA scheduler, not repeated manual refreshes or
    # forced invalidation. Keep real VBus reads and controller observations.
    async with asyncio.timeout(90):
        while not any(
            cap.setting.name.startswith("Anlage_Wf1_")
            for cap in relay.data.configuration.values()
        ):
            await asyncio.sleep(0.1)
    assert runtime.capture is None
    assert (Peer.writes, Peer.saves) == before
    print(
        "DEVELOPER_VBUS independent live capability recovery PASS "
        f"coverage={relay.data.selector_coverage}",
        flush=True,
    )


async def native_configuration_evidence(hass, entry):
    """Read the public diagnostics projection, including unavailable controls."""
    from custom_components.deltasol.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    diagnostic = await async_get_config_entry_diagnostics(hass, entry)
    return diagnostic["configuration_controls"]


def require_inactive_configuration(hass, entity, previous, controls):
    """HA omits extra attributes for unavailable entities; diagnostics retains them."""
    state = hass.states.get(entity)
    assert state and state.state == "unavailable", (entity, previous, state)
    row = controls[previous.attributes["parameter"]]
    assert row["observation_quality"] == "inactive", row
    assert row["command_identity_current"] is False, row
    assert row["value"] is None, row
    for key in ("last_observed_value", "last_observed_at"):
        assert row[key] == previous.attributes[key], (key, previous, row)


async def native_solar_topology_dependencies(
    hass, registry, entry, *, full_rotation=False
):
    """The same real native topology regression runs before and during release."""
    from homeassistant.exceptions import HomeAssistantError

    names = ("Solar_Wf1_Roehrenkollektor_tBeginn", "Solar_Wf1_ExtWT_dTein")
    relay = vbus_owner(entry.runtime_data)
    previous = {}
    for name in names:
        uid = f"isolated-gateway_7112_{name}_configuration"
        entity = registry.async_get_entity_id("number", "deltasol", uid)
        assert entity, name
        state = hass.states.get(entity)
        assert state and state.state not in ("unknown", "unavailable"), state
        assert state.attributes["command_identity_current"] is True, state
        previous[uid] = (name, entity, state)
    topology = Peer.extra_values[3416]
    assert topology == 20201, topology
    topology_before = relay.data.selector_hints.get("Solar_SystemId")
    topology_before_at = relay.data.selector_observation_times.get("Solar_SystemId")
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    indices = () if full_rotation else (3416,)
    try:
        Peer.extra_values[3416] = 10101
        await refresh_external_inventory(relay, *indices)
        await hass.async_block_till_done()
        topology_row = relay.data.selector_hints.get("Solar_SystemId")
        topology_at = relay.data.selector_observation_times.get("Solar_SystemId")
        assert (
            topology_row is not None
            and topology_row.status == "read"
            and topology_row.index == 3416
            and topology_row.value == 10101
            and "Solar_SystemId" not in relay.data.cached_selectors
            and topology_at is not None
            and (topology_before_at is None or topology_at > topology_before_at)
        ), (topology_before, topology_before_at, topology_row, topology_at)
        changed_topology_at = topology_at
        controls = await native_configuration_evidence(hass, entry)
        for _, entity, state in previous.values():
            require_inactive_configuration(hass, entity, state, controls)
            # HA can skip an unavailable entity before invoking its owner.
            # The safety outcome is no mutation, not a particular exception.
            try:
                await hass.services.async_call(
                    "number",
                    "set_value",
                    {"entity_id": entity, "value": float(state.state)},
                    blocking=True,
                )
            except HomeAssistantError:
                pass
            assert hass.states.get(entity).state == "unavailable"
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
    finally:
        Peer.extra_values[3416] = topology
    await refresh_external_inventory(relay, *indices)
    await hass.async_block_till_done()
    topology_row = relay.data.selector_hints.get("Solar_SystemId")
    topology_at = relay.data.selector_observation_times.get("Solar_SystemId")
    assert (
        topology_row is not None
        and topology_row.status == "read"
        and topology_row.index == 3416
        and topology_row.value == topology
        and "Solar_SystemId" not in relay.data.cached_selectors
        and topology_at is not None
        and topology_at > changed_topology_at
    ), (topology_row, changed_topology_at, topology_at)
    for uid, (name, entity, prior) in previous.items():
        assert registry.async_get_entity_id("number", "deltasol", uid) == entity
        state = hass.states.get(entity)
        assert state and float(state.state) == float(prior.state), (name, state)
        assert state.attributes["command_identity_current"] is True, state
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
    print(
        f"NATIVE_CONTRACT external Solar topology removal/restore PASS "
        f"full_rotation={full_rotation}",
        flush=True,
    )


async def native_heating_room_dependencies(hass, registry, entry):
    """Prove native alternative assignment, withdrawal and recovery over TCP."""
    from homeassistant.exceptions import HomeAssistantError

    name = "Heizung_Heizkreis1_Heizsystem_Raumeinfluss_Abweichung"
    uid = f"isolated-gateway_7112_{name}_configuration"
    relay = vbus_owner(entry.runtime_data)
    original = {index: Peer.extra_values[index] for index in (13978, 13834, 13851)}
    assert original[13834] > 0 and original[13851] == 0, original
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)

    async def refresh(*indices):
        await refresh_external_inventory(relay, *indices)
        await hass.async_block_till_done()

    def evidence(entity):
        return {
            "state": hass.states.get(entity) if entity else None,
            "peer_room_options": tuple(
                Peer.extra_values[index]
                for index in (13819, 13851, 13883, 13915, 13947)
            ),
            "peer_room_sensors": (Peer.extra_values[13834], Peer.extra_values[13866]),
            "peer_mode": Peer.extra_values[13978],
        }

    try:
        Peer.extra_values[13978] = 5
        await refresh(13978)
        entity = registry.async_get_entity_id("select", "deltasol", uid)
        expected = {1: "Minimum", 2: "Average", 3: "Maximum"}[Peer.settings[14175]]
        assert entity, evidence(entity)
        assert hass.states.get(entity).state == expected, evidence(entity)
        state = hass.states.get(entity)
        assert state.attributes["command_identity_current"] is True, state

        # The second independently configured room must keep the control live.
        Peer.extra_values[13851] = 1
        Peer.extra_values[13834] = 0
        await refresh(13851, 13834)
        assert hass.states.get(entity).state == expected, evidence(entity)
        state = hass.states.get(entity)
        assert state.attributes["command_identity_current"] is True, state

        # Now every possible room assignment is positively disproved.
        previous = hass.states.get(entity)
        Peer.extra_values[13851] = 0
        await refresh(13851)
        controls = await native_configuration_evidence(hass, entry)
        require_inactive_configuration(hass, entity, previous, controls)
        try:
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": entity, "option": expected},
                blocking=True,
            )
        except HomeAssistantError:
            pass
        assert hass.states.get(entity).state == "unavailable", evidence(entity)
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations

        Peer.extra_values[13834] = original[13834]
        await refresh(13834)
        assert registry.async_get_entity_id("select", "deltasol", uid) == entity
        assert hass.states.get(entity).state == expected, evidence(entity)
        state = hass.states.get(entity)
        assert state.attributes["command_identity_current"] is True, state
    finally:
        Peer.extra_values.update(original)
    await refresh(13978, 13834, 13851)
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
    print(
        "NATIVE_CONTRACT external Heating room alternative/withdrawal/restore PASS",
        flush=True,
    )


async def native_solar_assignment_dependencies(hass, registry, entry):
    """External assignment removal is a resolved inactive read, not a fault."""
    from custom_components.deltasol.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    name = "Solar_Sp1_dTein"
    uid = f"isolated-gateway_7112_{name}_configuration"
    entity = registry.async_get_entity_id("number", "deltasol", uid)
    assert entity
    previous = hass.states.get(entity)
    assert previous.attributes["command_identity_current"] is True, previous
    relay = vbus_owner(entry.runtime_data)
    dependency = "Solar_Relais1_Nr"
    assignment = Peer.extra_values[3452]
    assert assignment > 0
    dependents, _, _ = relay.data.affected_configuration(dependency)
    assert name in dependents, sorted(dependents)
    before = (Peer.writes, Peer.saves, Peer.bulk_saves)
    started = time.monotonic()
    sessions = Peer.sessions
    try:
        Peer.extra_values[3452] = 0
        await refresh_external_inventory(relay, 3452)
        await hass.async_block_till_done()
        report = await async_get_config_entry_diagnostics(hass, entry)
        require_inactive_configuration(
            hass, entity, previous, report["configuration_controls"]
        )
    finally:
        Peer.extra_values[3452] = assignment
    await refresh_external_inventory(relay, 3452)
    await hass.async_block_till_done()
    report = await async_get_config_entry_diagnostics(hass, entry)
    retained = report["configuration_controls"][name]
    assert registry.async_get_entity_id("number", "deltasol", uid) == entity
    current = hass.states.get(entity)
    assert float(current.state) == float(previous.state), current
    assert current.attributes["command_identity_current"] is True, current
    assert retained["command_identity_current"] is True, retained
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == before
    print(
        f"NATIVE_CONTRACT external solar assignment removal/restore PASS "
        f"seconds={time.monotonic() - started:.2f} grants={Peer.sessions - sessions}",
        flush=True,
    )


async def native_arrangement_activity_dependencies(hass, entry, registry):
    """Shared real HA Type 6/9 activity and four-mode reference journey.

    Only the isolated protocol peer changes external assignments. No physical
    command or synthetic HA state; every successful service has native readback.
    Restore the original reference flag for the developer workload.
    """
    from homeassistant.exceptions import HomeAssistantError

    def entity(name, kind):
        uid = f"isolated-gateway_7112_{name}_configuration"
        target = registry.async_get_entity_id(kind, "deltasol", uid)
        assert target, (name, kind)
        return target

    def mutations():
        return Peer.writes, Peer.saves, Peer.bulk_saves

    async def action(target, option, index, raw, saves):
        before = mutations()
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": target, "option": option},
            blocking=True,
        )
        assert hass.states.get(target).state == option
        assert Peer.settings[index] == raw
        assert mutations() == (before[0], before[1] + saves, before[2])

    async def reject(target, option, index, raw):
        before = mutations()
        try:
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": target, "option": option},
                blocking=True,
            )
        except HomeAssistantError:
            pass
        else:
            raise AssertionError(("Invalid native activity/reference accepted", target))
        assert Peer.settings[index] == raw
        assert mutations() == before

    async def external(index, raw):
        Peer.extra_values[index] = raw
        await refresh_external_inventory(vbus_owner(entry.runtime_data), index)
        await hass.async_block_till_done()

    identities = {}

    def remember(target):
        row = registry.async_get(target)
        identities[row.unique_id] = (
            target,
            row.device_id,
            hass.states.get(target).state,
        )

    root = "Anlage_Wf5_Funktionsblock"
    flag = entity(root + "_OBezugsrelais", "switch")
    original_flag = Peer.settings[7739]
    assert original_flag in (0, 1)
    if not original_flag:
        before = mutations()
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": flag}, blocking=True
        )
        assert Peer.settings[7739] == 1
        assert hass.states.get(flag).state == "on"
        assert mutations() == (before[0], before[1] + 1, before[2])
    logic = entity(root + "_Bezugsrelais_Modus", "select")
    assert Peer.settings[7740] == 0
    # RESOL's BX Plus reference logic defines NOR as inverse OR and NAND
    # as inverse AND. The controller owns evaluation; HA owns the exact
    # setting, readback and dependency guard, never a second relay evaluator.
    await action(logic, "NOR", 7740, 2, 1)
    await action(logic, "NOR", 7740, 2, 0)
    assert Peer.extra_values[7596] == 4 and Peer.extra_values[7741] == 257
    # Live command preflight must reject a self-reference even before periodic
    # discovery has seen the external change. Never apply or replay a write.
    assert Peer.extra_values[7741] == 257
    Peer.extra_values[7741] = 259
    try:
        await reject(logic, "AND", 7740, 2)
    finally:
        await external(7741, 257)
    for option, raw in (("AND", 1), ("NAND", 3), ("OR", 0)):
        await action(logic, option, 7740, raw, 1)
        await action(logic, option, 7740, raw, 0)
        assert Peer.extra_values[7596] == 4 and Peer.extra_values[7741] == 257

    def configured(inventory, root, expected):
        state = hass.states.get(inventory)
        assert state.attributes["native_function_slot"] == root
        assert state.attributes["native_function_status"] == "configured"
        assert state.attributes["configured_activity"] == expected

    for slot, index, companion_index, companion_name, sensor in (
        (2, 6817, 6914, "Feststoffkessel_dTEin", 6831),
        (5, 7570, 7711, "Funktionsblock_dTEin", 7580),
    ):
        root = f"Anlage_Wf{slot}"
        mode = entity(root + "_Aktiviert_Modus", "select")
        companion = entity(root + "_" + companion_name, "number")
        inventory = registry.async_get_entity_id(
            "sensor",
            "deltasol",
            f"isolated-gateway_00_7112_function_{root}_inventory",
        )
        assert inventory, root

        original = Peer.settings[companion_index]
        native_value = hass.states.get(companion).state
        assert native_value not in ("unknown", "unavailable")
        assert Peer.settings[index] == 1
        assert hass.states.get(mode).state == "Activated"
        configured(inventory, root, "enabled")
        await action(mode, "Deactivated", index, 0, 1)
        await action(mode, "Deactivated", index, 0, 0)
        configured(inventory, root, "disabled")
        assert hass.states.get(companion).state == "unavailable"

        assigned = Peer.extra_values[sensor]
        # The real action reads its own fresh prerequisites. Inject the
        # external change at the peer, not the HA snapshot.
        Peer.extra_values[sensor] = 0
        try:
            await reject(mode, "Activated", index, 0)
        finally:
            await external(sensor, assigned)
        switch = index + 2
        assigned = Peer.extra_values[switch]
        Peer.extra_values[switch] = 0
        try:
            await reject(mode, "External switch", index, 0)
            Peer.extra_values[switch] = 4
            await action(mode, "External switch", index, 2, 1)
            await action(mode, "External switch", index, 2, 0)
            configured(inventory, root, "switch_controlled")
            await action(mode, "Activated", index, 1, 1)
            await action(mode, "Activated", index, 1, 0)
            configured(inventory, root, "enabled")
        finally:
            await external(switch, assigned)
        assert Peer.settings[companion_index] == original
        assert entity(root + "_" + companion_name, "number") == companion
        assert hass.states.get(companion).state == native_value
        assert entity(root + "_Aktiviert_Modus", "select") == mode
        remember(mode)
        remember(companion)
        remember(inventory)

    if not original_flag:
        before = mutations()
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": flag}, blocking=True
        )
        assert Peer.settings[7739] == 0
        assert hass.states.get(flag).state == "off"
        assert mutations() == (before[0], before[1] + 1, before[2])
    await hass.async_block_till_done()
    expected_logic = "OR" if original_flag else "unavailable"
    assert hass.states.get(logic).state == expected_logic, hass.states.get(logic)
    remember(flag)
    remember(logic)
    print("NATIVE_CONTRACT Type 6/9 and four reference modes PASS", flush=True)
    return identities


async def native_hqm_dependencies(hass, registry, *, restore=False):
    """DS-PAR-03/04/05: enable, immediately use both dependent native controls."""

    def entity(name, kind):
        return registry.async_get_entity_id(
            kind, "deltasol", f"isolated-gateway_7112_{name}_configuration"
        )

    async def action(domain, service, target, data, expected, save_delta):
        assert target, (domain, service)
        before = (Peer.writes, Peer.saves)
        await hass.services.async_call(
            domain, service, {"entity_id": target, **data}, blocking=True
        )
        state = hass.states.get(target).state
        assert (float(state) if isinstance(expected, float) else state) == expected
        assert (Peer.writes, Peer.saves) == (before[0], before[1] + save_delta)

    alternative = entity("Wmz1_OAlternativAnzeige", "switch")
    hqm_sensor = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{HQM_SENSOR_UID}"
    )
    assert alternative and hqm_sensor
    assert hass.states.get(alternative).state == "off"
    assert (
        registry.async_get(alternative).device_id
        == registry.async_get(hqm_sensor).device_id
    )
    await action("switch", "turn_on", alternative, {}, "on", 1)
    assert Peer.settings[17273] == 1
    unit = entity("Wmz1_AlternativAnzeigeEinheit", "select")
    factor = entity("Wmz1_AlternativAnzeigeFaktor", "number")
    assert unit and factor, (unit, factor)
    original_unit = hass.states.get(unit).state
    original_factor = float(hass.states.get(factor).state)
    assert original_unit != "unavailable"
    await action("select", "select_option", unit, {"option": "Gas"}, "Gas", 1)
    await action("number", "set_value", factor, {"value": 0.5000001}, 0.5000001, 1)
    assert Peer.settings[17275] == 5000001
    assert float(hass.states.get(hqm_sensor).state) == 1000
    if restore:
        await action(
            "number",
            "set_value",
            factor,
            {"value": original_factor},
            original_factor,
            1,
        )
        await action(
            "select", "select_option", unit, {"option": original_unit}, original_unit, 1
        )
        await action("switch", "turn_off", alternative, {}, "off", 1)
        assert Peer.settings[17273] == 0
        assert hass.states.get(unit).state == "unavailable"
        assert hass.states.get(factor).state == "unavailable"
    print("NATIVE_CONTRACT DS-PAR HQM dependency completion PASS", flush=True)


async def native_dashboard_hqm_owner(hass, registry, entry):
    """Field regression: a meter activity never consumes its controller card."""
    from homeassistant.auth.const import GROUP_ID_ADMIN

    from custom_components.deltasol import configuration_entity, dashboard

    # Exact predecessor qualification uses the original published contract.
    native_owner = hasattr(
        configuration_entity, "native_function_device_plan"
    ) or hasattr(configuration_entity, "native_meter_device")
    if not native_owner and (
        not hasattr(dashboard, "dashboard_meter_device") or not dashboard.enabled(entry)
    ):
        return
    activity = registry.async_get_entity_id(
        "select", "deltasol", "isolated-gateway_7112_Wmz1_Aktiviert_Modus_configuration"
    )
    meter_sensor = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{HQM_SENSOR_UID}"
    )
    controller_sensor = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
    )
    assert activity and meter_sensor and controller_sensor, (
        activity,
        meter_sensor,
        controller_sensor,
    )
    assert hass.states.get(activity).state == "Activated"
    controller_id = registry.async_get(controller_sensor).device_id
    meter_id = registry.async_get(meter_sensor).device_id
    activity_device = registry.async_get(activity).device_id
    assert controller_id != meter_id
    if native_owner:
        assert activity_device == meter_id
    if not dashboard.enabled(entry):
        return
    user = await hass.auth.async_create_user(
        "HQM ownership qualification", group_ids=[GROUP_ID_ADMIN]
    )
    view = next(
        item
        for item in dashboard.dashboard_objects(hass, user)
        if item["id"] == entry.entry_id
    )
    assets = {asset["id"]: asset for asset in view["objects"]}
    controller, meter = assets[controller_id], assets[meter_id]
    assert controller["category"] == "physical"
    assert meter["category"] == "logical"
    assert meter["object_kind"] == "meter"
    assert meter["physical_owner"] == controller_id
    assert any(
        row["entity_id"] == controller_sensor for row in controller["capabilities"]
    )
    assert any(row["role"] == "relay_mode" for row in controller["capabilities"])
    assert any(row["entity_id"] == activity for row in meter["capabilities"])
    assert (
        sum(
            row["entity_id"] == activity
            for asset in assets.values()
            for row in asset["capabilities"]
        )
        == 1
    )
    assert registry.async_get(activity).device_id == activity_device
    print(
        "NATIVE_CONTRACT physical controller and unique HQM projection PASS", flush=True
    )


async def native_pump_dependencies(hass, registry, *, restore=False):
    """DS-REL-02/03/06/07 and DS-PAR: verified mode and dependent recovery."""
    from homeassistant.exceptions import HomeAssistantError

    def entity(name):
        return registry.async_get_entity_id(
            "number", "deltasol", f"isolated-gateway_7112_{name}_configuration"
        )

    minimum = entity("Relais_Modul1_R1_MinDrehzahl")
    maximum = entity("Relais_Modul1_R1_MaxDrehzahl")
    em = registry.async_get_entity_id("select", "deltasol", EM_UID)
    unrelated = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
    sensor = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
    )
    em_sensor = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{EM_SENSOR_UID}"
    )
    assert minimum and maximum and em and unrelated and sensor and em_sensor
    assert (
        registry.async_get(minimum).device_id == registry.async_get(em_sensor).device_id
    )
    original_min, original_max = Peer.settings[2170], Peer.settings[2171]
    unrelated_state = hass.states.get(unrelated).state
    assert unrelated_state != "unavailable"
    assert hass.states.get(em).state == "Auto"
    durations = []

    def unaffected():
        assert hass.states.get(unrelated).state == unrelated_state
        assert float(hass.states.get(sensor).state) == 42

    async def number(target, index, value, *, changed):
        before = (Peer.writes, Peer.saves)
        started = time.monotonic()
        completed = False
        try:
            await hass.services.async_call(
                "number",
                "set_value",
                {"entity_id": target, "value": value},
                blocking=True,
            )
            completed = True
        finally:
            elapsed = time.monotonic() - started
            print(
                f"DEVELOPER_PUMP_ACTION index={index} value={value} "
                f"completed={completed} seconds={elapsed:.3f}",
                flush=True,
            )
        durations.append(elapsed)
        assert Peer.settings[index] == value
        assert float(hass.states.get(target).state) == value
        assert float(hass.states.get(minimum).state) == Peer.settings[2170]
        assert float(hass.states.get(maximum).state) == Peer.settings[2171]
        assert (Peer.writes, Peer.saves) == (before[0], before[1] + changed)
        unaffected()

    await number(minimum, 2170, 40, changed=1)
    await number(maximum, 2171, 70, changed=1)
    await number(minimum, 2170, 40, changed=0)
    before = (Peer.writes, Peer.saves)
    try:
        await hass.services.async_call(
            "number", "set_value", {"entity_id": minimum, "value": 71}, blocking=True
        )
    except HomeAssistantError:
        pass
    else:
        raise AssertionError("Invalid pump pair accepted")
    assert (Peer.writes, Peer.saves) == before and Peer.settings[2170] == 40
    if restore:
        await number(maximum, 2171, original_max, changed=1)
        await number(minimum, 2170, original_min, changed=1)

    for option in ("Off", "Auto"):
        before = (Peer.writes, Peer.saves)
        started = time.monotonic()
        completed = False
        try:
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": em, "option": option},
                blocking=True,
            )
            completed = True
        finally:
            elapsed = time.monotonic() - started
            print(
                f"DEVELOPER_PUMP_ACTION relay={option} "
                f"completed={completed} seconds={elapsed:.3f}",
                flush=True,
            )
        durations.append(elapsed)
        assert hass.states.get(em).state == option
        assert (Peer.writes, Peer.saves) == (before[0] + 1, before[1])
        if option == "Off":
            assert hass.states.get(minimum).state == "unavailable"
            assert hass.states.get(maximum).state == "unavailable"
        else:
            # Confirmed relay result no longer waits for the dependent read
            # grant. Require autonomous recovery of both exact controls.
            async with asyncio.timeout(30):
                while any(
                    hass.states.get(target).state in ("unknown", "unavailable")
                    for target in (minimum, maximum)
                ):
                    unaffected()
                    await asyncio.sleep(0.1)
            assert float(hass.states.get(minimum).state) == Peer.settings[2170]
            assert float(hass.states.get(maximum).state) == Peer.settings[2171]
        unaffected()
    print("NATIVE_CONTRACT DS-REL/PAR pump dependency completion PASS", flush=True)
    return durations


async def native_unit_dependencies(hass, registry, *, restore=False):
    """DS-PAR-03/04/05: unit changes keep identity and independent values."""

    def entity(name, kind):
        return registry.async_get_entity_id(
            kind, "deltasol", f"isolated-gateway_7112_{name}_configuration"
        )

    display = entity("TemperatureHysteresisSelector", "select")
    name = "Anlage_Wf2_Feststoffkessel_dTEin"
    compound = entity(name, "number")
    room_name = "Heizung_Heizkreis1_Raumthermostat1_dTRaum"
    room = entity(room_name, "number")
    assert display and compound and room
    original_unit = Peer.settings[60]
    original_value = Peer.settings[6914]
    before = (Peer.writes, Peer.saves)

    async def unit(selected):
        saves = Peer.saves
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": display, "option": "°F" if selected else "°C"},
            blocking=True,
        )
        assert Peer.settings[60] == selected and Peer.saves == saves + 1
        assert hass.states.get(display).state == ("°F" if selected else "°C")
        assert entity(name, "number") == compound
        assert entity(room_name, "number") == room
        assert float(hass.states.get(compound).state) == (
            Peer.settings[6914] * (1 + selected) / 10
        )
        assert float(hass.states.get(room).state) == (
            Peer.settings[13827] * (1 + selected) / 10
        )
        assert hass.states.get(compound).attributes["unit_of_measurement"] == (
            "°R" if selected else "K"
        )

    async def number(raw):
        saves = Peer.saves
        value = raw * (1 + Peer.settings[60]) / 10
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": compound, "value": value},
            blocking=True,
        )
        assert Peer.settings[6914] == raw and Peer.saves == saves + 1
        assert float(hass.states.get(compound).state) == value

    if not original_unit:
        await unit(1)
    assert float(hass.states.get(compound).state) == 10
    assert float(hass.states.get(room).state) == 2
    await number(60)
    await unit(0)
    await number(70)
    await unit(1)
    if restore:
        await number(original_value)
        if not original_unit:
            await unit(0)
    assert Peer.writes == before[0]
    assert Peer.saves == before[1] + 4 + (not original_unit) + (
        (1 + (not original_unit)) if restore else 0
    )
    print("NATIVE_CONTRACT DS-PAR unit dependency completion PASS", flush=True)


async def native_weekly_allocation_withdrawal(hass, registry, entry, slot, days):
    """Prove scoped preflight withdrawal and recovery of the actual live cohort."""
    from homeassistant.exceptions import HomeAssistantError

    relay = vbus_owner(entry.runtime_data)
    allocation = 18401 + 13 * slot
    expected = set(days)

    def live_days():
        result = {}
        for day in ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"):
            name = f"Wsu{slot}_Schaltuhr_Woche_Tag{day}_Daten"
            uid = f"isolated-gateway_7112_{name}_configuration"
            target = registry.async_get_entity_id("text", "deltasol", uid)
            state = hass.states.get(target) if target else None
            if state and state.state not in ("unknown", "unavailable"):
                assert state.attributes["command_identity_current"] is True, state
                result[day] = (uid, target, state)
        return result

    cohort = live_days()
    assert set(cohort) == expected, cohort
    monday = cohort["Mo"][1]
    assert Peer.extra_values[allocation] == 1
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    words = {index: tuple(value) for index, value in Peer.weekly_words.items()}
    try:
        Peer.extra_values[allocation] = 0
        try:
            await hass.services.async_call(
                "text",
                "set_value",
                {"entity_id": monday, "value": "09:00-10:00"},
                blocking=True,
            )
        except HomeAssistantError as error:
            rejection = str(error)
        else:
            raise AssertionError("Expired weekly allocation accepted")
        assert rejection, "Missing rejection evidence"
        controls = await native_configuration_evidence(hass, entry)
        for _, target, previous in cohort.values():
            require_inactive_configuration(hass, target, previous, controls)
        assert not live_days()
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
    finally:
        Peer.extra_values[allocation] = 1
    await refresh_external_inventory(relay, allocation)
    restored = live_days()
    assert set(restored) == expected, restored
    for day, (uid, target, previous) in cohort.items():
        assert registry.async_get_entity_id("text", "deltasol", uid) == target, day
        assert restored[day][2].state == previous.state, (day, restored[day])
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
    assert {index: tuple(value) for index, value in Peer.weekly_words.items()} == words
    print(
        f"NATIVE_CONTRACT weekly allocation withdrawal/restore PASS "
        f"slot={slot} verified_days={len(cohort)}",
        flush=True,
    )


async def native_weekly_dependencies(hass, registry, entry, *, restore=False):
    """DS-PAR-03/04/05: enable, observe, no-op and disable shared weekly days."""

    def entity(name, kind):
        return registry.async_get_entity_id(
            kind, "deltasol", f"isolated-gateway_7112_{name}_configuration"
        )

    timer = entity("Anlage_Wf8_OSchaltuhr", "switch")
    assert timer and hass.states.get(timer).state == "off"
    assert hass.states.get(timer).attributes["weekly_program_reference"] == 2
    before = (Peer.writes, Peer.saves, Peer.bulk_saves)
    words = {idx: list(Peer.weekly_words[idx]) for idx in range(18432, 18439)}

    async def action(enabled, changed):
        saves = Peer.saves
        await hass.services.async_call(
            "switch",
            "turn_on" if enabled else "turn_off",
            {"entity_id": timer},
            blocking=True,
        )
        assert Peer.settings[8331] == enabled
        assert Peer.saves == saves + changed
        assert hass.states.get(timer).state == ("on" if enabled else "off")
        for day in ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"):
            target = entity(f"Wsu2_Schaltuhr_Woche_Tag{day}_Daten", "text")
            assert target, day
            state = hass.states.get(target).state
            assert (state != "unavailable") == enabled, (day, state)
        assert Peer.extra_values[8377] == 2
        assert all(Peer.weekly_words[idx] == value for idx, value in words.items())
        assert (Peer.writes, Peer.bulk_saves) == (before[0], before[2])

    await action(True, 1)
    day = entity("Wsu2_Schaltuhr_Woche_TagMo_Daten", "text")
    await action(True, 0)
    await native_weekly_allocation_withdrawal(
        hass, registry, entry, 2, ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
    )
    await action(False, 1)
    if not restore:
        await action(True, 1)
    assert entity("Wsu2_Schaltuhr_Woche_TagMo_Daten", "text") == day
    assert Peer.saves == before[1] + (2 if restore else 3)
    print("NATIVE_CONTRACT DS-PAR weekly dependency completion PASS", flush=True)


async def native_partial_weekly_write(hass, entry, registry, *, request=None):
    """A lost acknowledgement must publish the actual partial day, never replay."""
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.deltasol import parameters
    from custom_components.deltasol.configuration import configuration_change_view

    uid = "isolated-gateway_7112_Wsu1_Schaltuhr_Woche_TagMo_Daten_configuration"
    schedule = registry.async_get_entity_id("text", "deltasol", uid)
    assert schedule
    original = hass.states.get(schedule).state
    original_words = list(Peer.weekly_words[18419])
    assert original in ("08:00-10:00, 18:00-20:00", "08:30-10:00, 18:00-20:00")
    runtime = entry.runtime_data
    relay = vbus_owner(runtime)
    before = (Peer.writes, Peer.saves, Peer.bulk_saves)
    siblings = {
        key: cap.raw
        for key, cap in relay.data.configuration.items()
        if cap.setting.weekly_slot is not None and key != uid
    }
    other_words = {
        index: tuple(words)
        for index, words in Peer.weekly_words.items()
        if index != 18419
    }

    def assert_siblings():
        assert all(
            key in relay.data.configuration and relay.data.configuration[key].raw == raw
            for key, raw in siblings.items()
        )
        assert all(
            tuple(Peer.weekly_words[index]) == words
            for index, words in other_words.items()
        )

    # First word changes physically, its acknowledgement is lost. The
    # requested third interval lives in word two, which is never sent.
    # Exercise the actual production failure cooldown, not a synthetic error
    # or a timing lottery. Allow an independent refresh to enter while the
    # native write owns the lock and the peer acknowledgement has been lost.
    cooldown = threading.Event()
    release = threading.Event()
    refresh_entered = asyncio.Event()
    original_sleep = parameters.sleep
    original_refresh = relay._async_update_data

    def hold_failure_cooldown(seconds):
        health = relay.api.parameter_transport_health() or {}
        if (
            Peer.fail_bulk_subindex is None
            and health.get("consecutive_transport_failures")
            and not cooldown.is_set()
        ):
            cooldown.set()
            if not release.wait(12):
                raise AssertionError("Concurrent refresh did not enter")
        original_sleep(seconds)

    async def observe_refresh():
        # An already queued scheduled refresh can own HA's refresh lock.
        # It also participates in the race; do not require a second entry.
        refresh_entered.set()
        return await original_refresh()

    async def write():
        try:
            await hass.services.async_call(
                "text",
                "set_value",
                {
                    "entity_id": schedule,
                    "value": "06:00-07:00, 09:00-10:00, 11:00-12:00",
                },
                blocking=True,
            )
        except HomeAssistantError as error:
            outcome = str(error)
            assert "outcome uncertain: partial" in outcome, outcome
            return outcome
        raise AssertionError("Partial weekly write reported success")

    # Finish any earlier refresh so the new refresh is observed entering
    # during the failed write's independent readback cooldown.
    await relay.async_refresh()
    assert relay.last_update_success
    assert hass.states.get(schedule).state == original
    Peer.fail_bulk_subindex = 0
    try:
        with (
            patch.object(parameters, "SESSION_GAP_SECONDS", 1.5),
            patch.object(parameters, "sleep", hold_failure_cooldown),
            patch.object(relay, "_async_update_data", observe_refresh),
        ):
            command = asyncio.create_task(write())
            refresh = None
            try:
                assert await asyncio.to_thread(cooldown.wait, 10)
                refresh = asyncio.create_task(relay.async_refresh())
                await asyncio.wait_for(refresh_entered.wait(), 8)
                await asyncio.sleep(0)
                assert relay._lock.locked()
                assert relay.last_update_success, relay.last_exception
                assert (
                    relay.api.parameter_transport_health()[
                        "consecutive_transport_failures"
                    ]
                    > 0
                )
                assert not command.done()
                assert not refresh.done()
            finally:
                release.set()
                outcome = await command
                if refresh is not None:
                    await refresh
        assert relay.last_update_success, relay.last_exception
        assert not relay._control_recovery
        print(
            "NATIVE_CONTRACT refresh during uncertain-write cooldown PASS", flush=True
        )
        assert Peer.fail_bulk_subindex is None
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == before
        assert Peer.weekly_words[18419] == [0x28241C18, -1, -1]
        assert hass.states.get(schedule).state == "06:00-07:00, 09:00-10:00", {
            "state": hass.states.get(schedule).state,
            "live": uid in relay.data.configuration,
            "outcome": outcome,
            "coordinator_current": relay.last_update_success,
            "http_current": relay.telemetry.last_update_success,
            "control_recovery": relay._control_recovery,
            "pending_relays": sorted(relay._pending_relay_recovery),
            "pending_names": sorted(relay._pending_names),
            "property_reason": relay.data.property_reasons.get(
                "Wsu1_Schaltuhr_Woche_TagMo_Daten"
            ),
            "retained": uid in relay.data.retained_settings,
            "health": relay.api.parameter_transport_health(),
        }
        assert_siblings()
        record = runtime.configuration_changes[uid]
        stored = await runtime.capture_store.async_load()
        assert stored["configuration_changes"][uid] == record
        assert record["pending"] and record["previous"]["value"] == original
        review = configuration_change_view(record, relay.data.configuration[uid])
        assert review["status"] == "change_uncertain" and review["undo"]
        if request is None:
            await relay.async_set_configuration(
                uid, None, change_action="undo", change_token=review["token"]
            )
        else:
            restored = await request(schedule, review["token"])
            assert restored["success"], restored
        assert hass.states.get(schedule).state == original
        assert_siblings()
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == (
            before[0],
            before[1],
            before[2] + 1,
        )
        persisted_words = json.loads(Peer.weekly_file.read_text(encoding="utf-8"))
        assert persisted_words["18419"] == original_words
    finally:
        Peer.fail_bulk_subindex = None
    print("NATIVE_CONTRACT partial weekly readback and reviewed undo PASS", flush=True)


async def native_partial_dependency_readback(hass, registry):
    """A verified write with refused dependent read is partial, never replayed."""
    from homeassistant.exceptions import HomeAssistantError

    def entity(name, kind):
        return registry.async_get_entity_id(
            kind, "deltasol", f"isolated-gateway_7112_{name}_configuration"
        )

    flag = entity("Wmz1_OAlternativAnzeige", "switch")
    assert flag
    was_enabled = hass.states.get(flag).state == "on"

    async def flag_action(enabled):
        await hass.services.async_call(
            "switch",
            "turn_on" if enabled else "turn_off",
            {"entity_id": flag},
            blocking=True,
        )

    if not was_enabled:
        await flag_action(True)
    factor = entity("Wmz1_AlternativAnzeigeFaktor", "number")
    unit = entity("Wmz1_AlternativAnzeigeEinheit", "select")
    unrelated = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
    sensor = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
    )
    assert factor and unit and unrelated and sensor
    original = Peer.settings[17275]
    wanted = original + 1
    expected_unit = hass.states.get(unit).state
    unrelated_state = hass.states.get(unrelated).state
    assert expected_unit != "unavailable" and unrelated_state != "unavailable"

    async def number(raw):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": factor, "value": raw / 10000000},
            blocking=True,
        )

    before = (Peer.writes, Peer.saves, Peer.refused_dependency_reads)
    # Permit the independent target verification to read the unit once after
    # the save; refuse subsequent unit reads in the dependent observation.
    Peer.refuse_after_save = (17274, before[1] + 1, 1)
    try:
        try:
            await number(wanted)
        except HomeAssistantError as error:
            assert "Mutation verified; dependent reconciliation incomplete" in str(
                error
            ), str(error)
        else:
            raise AssertionError("Partial dependent readback reported success")
        assert Peer.refused_dependency_reads > before[2]
        assert Peer.settings[17275] == wanted
        assert float(hass.states.get(factor).state) == wanted / 10000000
        assert hass.states.get(unit).state == "unavailable"
        assert hass.states.get(unrelated).state == unrelated_state
        assert float(hass.states.get(sensor).state) == 42
        assert (Peer.writes, Peer.saves) == (before[0], before[1] + 1)
    finally:
        Peer.refuse_after_save = None

    # Wait for the ordinary scheduled read-only recovery, not a forced refresh.
    async with asyncio.timeout(30):
        while hass.states.get(unit).state != expected_unit:
            await asyncio.sleep(0.1)
    assert (Peer.writes, Peer.saves) == (before[0], before[1] + 1)
    assert float(hass.states.get(factor).state) == wanted / 10000000
    await number(original)
    assert Peer.settings[17275] == original
    assert Peer.saves == before[1] + 2
    if not was_enabled:
        await flag_action(False)
    print("NATIVE_CONTRACT DS-PAR partial readback and recovery PASS", flush=True)


def operational_ids(snapshot):
    """Use the same native property contracts in both published artifacts."""
    from custom_components.deltasol.configuration import is_operating_control

    return set(snapshot.capabilities) | {
        uid
        for uid, cap in snapshot.configuration.items()
        if is_operating_control(cap.setting)
    }


async def scheduled_cadence(relay, ids, seconds):
    """Measure ordinary native scheduling, without synthetic timestamps or reads."""
    from datetime import UTC, datetime
    from math import ceil

    from custom_components.deltasol.parameters import find_device

    assert ids and seconds > 0
    stamps = {uid: relay.data.last_observation(uid)[1] for uid in ids}
    gaps = {uid: [] for uid in sorted(ids)}
    peak_ages = {}
    unavailable = set()
    end_unavailable = set()
    sample_interval = 0.25
    expected_ticks = ceil(seconds / sample_interval)
    sampled_ticks = 0
    fresh = dict.fromkeys(sorted(ids), 0)
    stale = dict.fromkeys(sorted(ids), 0)
    age_thresholds = (5, 10, 15, 30, 60)
    age_bands = dict.fromkeys(age_thresholds, 0)
    unavailable_ticks = dict.fromkeys(sorted(ids), 0)
    http_before = {
        key: relay.telemetry.http_statistics[key]
        for key in ("successful_polls", "failed_polls", "comparable_poll_windows")
    }
    active_grant_ticks = 0
    before = (Peer.grants, Peer.sessions, Peer.reads, Peer.lookups)
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    trace = []
    renewals = []
    started = time.monotonic()
    initial_grant_active = Peer.owner.locked()

    def sample(*, count_age=False):
        nonlocal sampled_ticks, active_grant_ticks
        snapshot = relay.data
        live = {**snapshot.capabilities, **snapshot.configuration}
        telemetry = relay.telemetry
        inventory = telemetry.observed_inventory
        now = datetime.now(UTC)
        if count_age:
            sampled_ticks += 1
            active_grant_ticks += int(Peer.owner.locked())
        renewed = []
        end_unavailable.clear()
        for uid in ids:
            stamp = snapshot.last_observation(uid)[1]
            old = stamps[uid]
            if stamp is not None and old is not None and stamp > old:
                gaps[uid].append((stamp - old).total_seconds())
                renewed.append(uid)
            stamps[uid] = stamp
            cap = live.get(uid)
            available = (
                cap is not None
                and stamp is not None
                and relay.last_update_success
                and telemetry.last_update_success
                and find_device(inventory, cap.controller.address) == cap.controller
                and find_device(inventory, cap.device.address) == cap.device
            )
            if not available:
                unavailable.add(uid)
                end_unavailable.add(uid)
            age = (now - stamp).total_seconds() if stamp is not None else None
            if age is not None:
                peak_ages[uid] = max(age, peak_ages.get(uid, 0))
            if count_age:
                if available and age >= 0:
                    for threshold in age_thresholds:
                        age_bands[threshold] += int(age <= threshold)
                if not available:
                    unavailable_ticks[uid] += 1
                elif 0 <= age <= 5:
                    fresh[uid] += 1
                else:
                    stale[uid] += 1
        if renewed:
            renewals.append(
                {
                    "seconds": time.monotonic() - started,
                    "grant_counter": Peer.grants,
                    "ids": sorted(renewed),
                }
            )

    # Listener events retain the original renewal/peak-age evidence, but
    # never contribute extra observations to the fixed-time age denominator.
    unsubscribe = relay.async_add_listener(sample)
    assert Peer.cadence_trace is None
    Peer.cadence_trace = trace
    next_slot = 0
    try:
        while next_slot < expected_ticks:
            delay = started + next_slot * sample_interval - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            elapsed = time.monotonic() - started
            if elapsed >= seconds:
                break
            # A delayed event loop may miss slots. Never backfill those with
            # the newest value or silently reduce the freshness denominator.
            next_slot = max(next_slot + 1, int(elapsed / sample_interval) + 1)
            sample(count_age=True)
        if (remaining := seconds - (time.monotonic() - started)) > 0:
            await asyncio.sleep(remaining)
        sample()
    finally:
        Peer.cadence_trace = None
        unsubscribe()
    finished = time.monotonic()
    # Copy the independent peer's recorded wire evidence. A boundary grant
    # may still be in progress; never claim it completed inside the window.
    grant_trace = []
    for row in trace:
        end = row["end"]
        lookups = [value for stamp, value in row["lookup_hashes"] if stamp <= finished]
        reads = [index for stamp, index in row["read_indices"] if stamp <= finished]
        grant_trace.append(
            {
                "grant": row["grant"],
                "start_seconds": row["start"] - started,
                "end_seconds": (
                    end - started if end is not None and end <= finished else None
                ),
                "lookup_requests": len(lookups),
                "scalar_read_requests": len(reads),
                "lookup_hashes": sorted(set(lookups)),
                "read_indices": sorted(set(reads)),
            }
        )
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
    assert 0 < sampled_ticks <= expected_ticks
    assert all(
        fresh[uid] + stale[uid] + unavailable_ticks[uid] == sampled_ticks for uid in ids
    )
    missed_ticks = expected_ticks - sampled_ticks
    total_samples = expected_ticks * len(ids)
    assert age_bands[5] == sum(fresh.values())
    assert list(age_bands.values()) == sorted(age_bands.values())
    intervals = [gap for values in gaps.values() for gap in values]
    after = (Peer.grants, Peer.sessions, Peer.reads, Peer.lookups)
    now = datetime.now(UTC)
    return {
        "seconds": finished - started,
        "grant_trace": {
            "initial_grant_active": initial_grant_active,
            "untraced_grants": max(0, after[0] - before[0] - len(grant_trace)),
            "grants": grant_trace,
            "renewals": renewals,
        },
        "ids": sorted(ids),
        "renewed": sorted(uid for uid, values in gaps.items() if values),
        "unrenewed": sorted(uid for uid, values in gaps.items() if not values),
        "unavailable": sorted(unavailable),
        "intervals": len(intervals),
        "within_5s": sum(gap <= 5 for gap in intervals),
        "max_gap": max(intervals, default=None),
        "http_observations": {
            key: relay.telemetry.http_statistics[key] - value
            for key, value in http_before.items()
        },
        "end_unavailable": sorted(end_unavailable),
        "peer_grant_occupancy": {
            "active_sample_ticks": active_grant_ticks,
            "observed_sample_ticks": sampled_ticks,
            "observed_fraction": active_grant_ticks / sampled_ticks,
            "missed_ticks": missed_ticks,
        },
        "observation_age": {
            "threshold_seconds": 5,
            "sample_interval_seconds": sample_interval,
            "expected_ticks": expected_ticks,
            "sampled_ticks": sampled_ticks,
            "missed_ticks": missed_ticks,
            "total_property_samples": total_samples,
            "fresh_samples": sum(fresh.values()),
            "stale_samples": sum(stale.values()),
            "unavailable_samples": sum(unavailable_ticks.values()),
            "missed_property_samples": missed_ticks * len(ids),
            "fresh_fraction": sum(fresh.values()) / total_samples,
            "age_at_most_seconds": {
                str(threshold): {
                    "samples": count,
                    "fraction": count / total_samples,
                }
                for threshold, count in age_bands.items()
            },
            "fresh_by_uid": fresh,
            "stale_by_uid": stale,
            "unavailable_by_uid": unavailable_ticks,
        },
        "max_gap_by_uid": {
            uid: max(values, default=None) for uid, values in gaps.items()
        },
        "peak_age_by_uid": peak_ages,
        "end_age_by_uid": {
            uid: (now - stamp).total_seconds() if stamp is not None else None
            for uid, stamp in stamps.items()
        },
        "traffic": dict(
            zip(
                ("grants", "connections", "reads", "lookups"),
                (end - start for start, end in zip(before, after, strict=True)),
                strict=True,
            )
        ),
    }


async def field_paced_cadence(relay, ids, normal_read_gap):
    """Compare the same bounded delayed TCP/HTTP-cache hypothesis on both releases."""
    from copy import deepcopy
    from datetime import timedelta

    from custom_components import deltasol

    telemetry = relay.telemetry
    assert ids and ids <= operational_ids(relay.data)
    await await_native_control_recovery(relay, ids)
    original_interval = telemetry._normal_http_interval or telemetry.update_interval
    original_packets = (
        Peer.packet_timestamp,
        Peer.snapshot_timestamp,
        Peer.all_packet_timestamps,
    )
    before = (Peer.writes, Peer.saves, Peer.bulk_saves)
    assert Peer.paced_wire is None
    assert Peer.paced_renewal_gap == 2.5
    # Field captures motivate slower acquisition/operation/release. These
    # deliberate peer delays are not a calibrated model of actual firmware.
    pacing = (3.0, 0.10, 1.0)
    try:
        Peer.packet_timestamp = int(time.time())
        Peer.snapshot_timestamp = Peer.packet_timestamp
        Peer.all_packet_timestamps = True
        Peer.paced_last_release = 0.0
        Peer.paced_http.clear()
        Peer.paced_acquiring.clear()
        Peer.paced_wire = pacing
        # HA exposes update_interval as a property with a setter, not a
        # deletable instance attribute. Use that setter on both releases.
        telemetry.update_interval = timedelta(seconds=5)
        if telemetry._normal_http_interval is not None:
            telemetry._normal_http_interval = telemetry.update_interval
        with ExitStack() as controlled:
            controlled.enter_context(
                patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 1.5)
            )
            controlled.enter_context(
                patch.object(deltasol, "DISCOVERY_BATCH_GAP_SECONDS", normal_read_gap)
            )
            # Both artifacts must actually run at the declared fixed HTTP
            # cadence. The candidate's policy otherwise restores its configured
            # minimum on the first poll. Isolate that test input from the
            # retained policy; the separate automatic-policy test is unpatched.
            timing = getattr(telemetry, "http_timing", None)
            if timing is not None:
                fixed = deepcopy(timing)
                controlled.enter_context(patch.object(telemetry, "http_timing", fixed))
                controlled.enter_context(
                    patch.object(telemetry, "http_startup_trial", False)
                )
                controlled.enter_context(
                    patch.object(fixed, "interval", return_value=5)
                )
            await telemetry.async_refresh()
            assert telemetry.last_update_success
            assert telemetry.update_interval == timedelta(seconds=5)
            metrics = await scheduled_cadence(relay, ids, 150)
            assert telemetry.update_interval == timedelta(seconds=5)
            metrics["peer_http"] = dict(Peer.paced_http)
            metrics["profile"] = {
                "offer_delay_seconds": pacing[0],
                "request_delay_seconds": pacing[1],
                "release_delay_seconds": pacing[2],
                "minimum_peer_renewal_gap_seconds": 2.5,
                "http_interval_seconds": 5,
                "window_seconds": 150,
            }
        # Emit the actual window before any acceptance assertion, so failed
        # comparative cases retain their wire, freshness and availability proof.
        print(
            "DEVELOPER_PERFORMANCE field-paced observation "
            + json.dumps(metrics, sort_keys=True),
            flush=True,
        )
        assert metrics["traffic"]["grants"] > 0
        # A 150-second fixed five-second window must not silently revert
        # to a slower configured cadence. Allow the same 1.5x spacing
        # tolerance as the communication evidence contract.
        assert metrics["peer_http"]["polls"] >= 20, metrics["peer_http"]
        # Zero cached responses is a valid improvement, not a failure of
        # the delayed peer fixture. Count all actual peer responses.
        assert metrics["peer_http"]["polls"] == (
            metrics["peer_http"].get("cached", 0)
            + metrics["peer_http"].get("renewed", 0)
        ), metrics["peer_http"]
        # The predecessor may have no renewal opportunity; that is a
        # comparative result, not a reason to discard the observation.
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == before
        return metrics
    finally:
        Peer.paced_wire = None
        Peer.paced_acquiring.clear()
        (
            Peer.packet_timestamp,
            Peer.snapshot_timestamp,
            Peer.all_packet_timestamps,
        ) = original_packets
        # Preserve a real outage's adaptive cadence until the normal HTTP
        # refresh restores its configured interval. Otherwise restore directly.
        if telemetry._normal_http_interval is not None:
            telemetry._normal_http_interval = original_interval
        else:
            telemetry.update_interval = original_interval
        await telemetry.async_refresh()


def assert_native_function_completion(native):
    """DIA-04: verify the native report against the independent wire fixture."""
    functions = native["functions"]
    summary = native["evidence_summary"]
    rows = summary["by_slot"]
    # These are the eight arrangement types configured by this peer, not a
    # claim about the physical site or eight already understood functions.
    for number, expected_type in enumerate((2, 6, 11, 9, 9, 5, 8, 3), 1):
        slot = f"Anlage_Wf{number}"
        function = functions[slot]
        assert function["status"] == "configured", function
        assert function["type_value"] == expected_type, function
        row = rows[slot]
        evidence = row["completion_evidence"]
        assert evidence["activity"] == "confirmed", (slot, evidence)
        assert evidence["scope_confirmed"], (slot, evidence)
        assert evidence["expected_property_count"] > 0, (slot, evidence)
        assert evidence["expected_reference_count"] > 0, (slot, evidence)
        assert not row["fully_understood"], (slot, evidence)
        assert (
            not evidence["identity_confirmed"]
            or evidence["unresolved_properties"]
            or evidence["unresolved_references"]
        ), (slot, evidence)

    # The peer supplies a valid type-6 identity and measured control, but
    # deliberately leaves its weekly reference unassigned. Wf4 has a known
    # type yet refuses the reference-enable lookup; absence is not inactive.
    solid_fuel = rows["Anlage_Wf2"]["completion_evidence"]
    assert solid_fuel["identity_confirmed"], solid_fuel
    assert "Anlage_Wf2_Feststoffkessel_dTEin" in solid_fuel["verified_controls"]
    assert solid_fuel["unresolved_references"]["Anlage_Wf2_SchaltuhrNr"] == "unassigned"
    block = rows["Anlage_Wf4"]["completion_evidence"]
    assert not block["identity_confirmed"], block  # Peer supplies no instance number.
    assert (
        block["unresolved_properties"]["Anlage_Wf4_Funktionsblock_OBezugsrelais"]
        == "read_refused"
    )
    assert (
        block["unresolved_properties"]["Anlage_Wf4_Funktionsblock_dTEin"]
        == "applicability_not_confirmed"
    )

    # The same peer supplies this complete solar store. A report that always
    # counts zero must also fail against the actual native discovery entity.
    solar = rows["Solar_Sp1"]
    assert solar["fully_understood"], solar
    assert solar["completion_evidence"]["expected_property_count"] == 10, solar
    assert solar["completion_evidence"]["expected_reference_count"] == 2, solar
    assert len(solar["completion_evidence"]["verified_controls"]) == 10, solar
    assert not solar["completion_evidence"]["unresolved_properties"], solar
    assert not solar["completion_evidence"]["unresolved_references"], solar

    configured = {
        slot
        for slot, function in functions.items()
        if function["family"] != "weekly"
        and function["status"] == "configured"
        and not function.get("identity_conflict")
    }
    assert set(rows) == configured
    assert summary["configured_slots"] == len(configured)
    assert summary["fully_understood"] == sum(
        row["fully_understood"] for row in rows.values()
    )
    assert summary["completion_semantics"] == "verified_configuration_and_mapping"
    print(
        "NATIVE_CONTRACT DIA-04 eight configured arrangement slots PASS "
        f"configured={len(configured)} fully_understood={summary['fully_understood']}",
        flush=True,
    )


def record_priority_service(priority_service, row):
    key = (
        row.get("base_priority") or "unknown",
        row.get("effective_priority") or "unknown",
    )
    stats = priority_service.setdefault(
        key,
        {
            "sessions": 0,
            "physical_grants": 0,
            "healthy_grants": 0,
            "occupied_seconds": 0.0,
            "operation_seconds": 0.0,
            "session_seconds": 0.0,
            "read_requests": 0,
            "lookup_requests": 0,
            "request_kinds": Counter(),
            "hard_reasons": Counter(),
            "hard_grants_by_reason": Counter(),
            "transport_failures": 0,
            "release_recoveries": 0,
            "semantic_complete": 0,
            "semantic_partial": 0,
            "semantic_no_progress": 0,
            "semantic_receipt_missing": 0,
            "semantic_expected_members": 0,
            "semantic_completed_members": 0,
            "plan_identities": Counter(),
            "by_request_kind": {},
        },
    )
    physical_grants = row.get("physical_grants", 0)
    stats["sessions"] += 1
    stats["physical_grants"] += physical_grants
    stats["healthy_grants"] += int(
        physical_grants > 0 and row.get("healthy_grant") is True
    )
    stats["occupied_seconds"] += row.get("occupied_seconds", 0.0)
    stats["operation_seconds"] += row.get("phase_seconds", {}).get("operation", 0.0)
    stats["session_seconds"] += row.get("phase_seconds", {}).get("session", 0.0)
    stats["read_requests"] += row.get("read_requests", 0)
    stats["lookup_requests"] += row.get("lookup_requests", 0)
    stats["request_kinds"][row.get("request_kind") or "unknown"] += physical_grants
    request_kind = row.get("request_kind") or "unknown"
    kind_stats = stats["by_request_kind"].setdefault(
        request_kind,
        {
            "sessions": 0,
            "physical_grants": 0,
            "healthy_grants": 0,
            "occupied_seconds": 0.0,
            "operation_seconds": 0.0,
            "session_seconds": 0.0,
            "read_requests": 0,
            "lookup_requests": 0,
            "transport_failures": 0,
            "release_recoveries": 0,
            "semantic_complete": 0,
            "semantic_partial": 0,
            "semantic_no_progress": 0,
            "semantic_receipt_missing": 0,
            "semantic_expected_members": 0,
            "semantic_completed_members": 0,
            "phase_seconds": {},
        },
    )
    kind_stats["sessions"] += 1
    kind_stats["physical_grants"] += physical_grants
    kind_stats["healthy_grants"] += int(
        physical_grants > 0 and row.get("healthy_grant") is True
    )
    kind_stats["occupied_seconds"] += row.get("occupied_seconds", 0.0)
    kind_stats["operation_seconds"] += row.get("phase_seconds", {}).get(
        "operation", 0.0
    )
    kind_stats["session_seconds"] += row.get("phase_seconds", {}).get("session", 0.0)
    kind_stats["read_requests"] += row.get("read_requests", 0)
    kind_stats["lookup_requests"] += row.get("lookup_requests", 0)
    kind_stats["transport_failures"] += int(
        row.get("failure") is not None and not row.get("deferred")
    )
    kind_stats["release_recoveries"] += int(bool(row.get("release_recovered")))
    for phase, seconds in row.get("phase_seconds", {}).items():
        kind_stats["phase_seconds"][phase] = (
            kind_stats["phase_seconds"].get(phase, 0.0) + seconds
        )
    if row.get("hard_reason"):
        stats["hard_reasons"][row["hard_reason"]] += 1
        if physical_grants:
            stats["hard_grants_by_reason"][row["hard_reason"]] += physical_grants
    stats["transport_failures"] += int(
        row.get("failure") is not None and not row.get("deferred")
    )
    stats["release_recoveries"] += int(bool(row.get("release_recovered")))
    completion = row.get("semantic_completion")
    if physical_grants:
        plan = row.get("plan_identity")
        if isinstance(plan, tuple) and plan and isinstance(plan[0], str):
            stats["plan_identities"][plan[0]] += physical_grants
        if completion is not None:
            expected = completion.get("expected_members", ())
            completed = completion.get("completed_members", ())
            stats["semantic_expected_members"] += len(expected)
            stats["semantic_completed_members"] += len(completed)
            stats["semantic_no_progress"] += int(not completed)
            kind_stats["semantic_expected_members"] += len(expected)
            kind_stats["semantic_completed_members"] += len(completed)
            kind_stats["semantic_no_progress"] += int(not completed)
        else:
            stats["semantic_receipt_missing"] += physical_grants
            kind_stats["semantic_receipt_missing"] += physical_grants
    if completion:
        stats["semantic_complete"] += int(completion.get("complete") is True)
        stats["semantic_partial"] += int(
            completion.get("complete") is False
            and bool(completion.get("completed_members"))
        )
        kind_stats["semantic_complete"] += int(completion.get("complete") is True)
        kind_stats["semantic_partial"] += int(
            completion.get("complete") is False
            and bool(completion.get("completed_members"))
        )


def priority_service_summary(priority_service, receipt_gaps):
    request_kinds = Counter()
    hard_grants = Counter()
    by_request_kind = {}
    for stats in priority_service.values():
        request_kinds.update(stats["request_kinds"])
        hard_grants.update(stats["hard_grants_by_reason"])
        for kind, row in stats["by_request_kind"].items():
            aggregate = by_request_kind.setdefault(
                kind,
                {key: 0 for key in row if key != "phase_seconds"}
                | {"phase_seconds": {}},
            )
            for key, value in row.items():
                if key == "phase_seconds":
                    for phase, seconds in value.items():
                        aggregate[key][phase] = aggregate[key].get(phase, 0.0) + seconds
                else:
                    aggregate[key] += value
    return {
        "receipt_count": sum(stats["sessions"] for stats in priority_service.values()),
        "receipt_gaps": receipt_gaps,
        "request_kinds": dict(request_kinds),
        "hard_grants_by_reason": dict(hard_grants),
        "by_request_kind": {
            kind: {
                **row,
                "occupied_seconds": round(row["occupied_seconds"], 3),
                "operation_seconds": round(row["operation_seconds"], 3),
                "session_seconds": round(row["session_seconds"], 3),
                "phase_seconds": {
                    phase: round(seconds, 3)
                    for phase, seconds in row["phase_seconds"].items()
                },
            }
            for kind, row in sorted(by_request_kind.items())
        },
        "by_priority": {
            f"{base}/{effective}": {
                **stats,
                "request_kinds": dict(stats["request_kinds"]),
                "hard_reasons": dict(stats["hard_reasons"]),
                "hard_grants_by_reason": dict(stats["hard_grants_by_reason"]),
                "repeated_plan_identities": {
                    identity: count
                    for identity, count in stats["plan_identities"].most_common()
                    if count > 1
                },
                "occupied_seconds": round(stats["occupied_seconds"], 3),
                "operation_seconds": round(stats["operation_seconds"], 3),
                "session_seconds": round(stats["session_seconds"], 3),
            }
            for (base, effective), stats in sorted(priority_service.items())
        },
    }


async def observe_capture_completion(
    hass, entry, registry, *, phase, button=None, trace=None, session_cursor=None
):
    """Black-box capture liveness: public native state and independent peer frames.

    This observer neither advances the scheduler nor calculates its priorities.
    The calling journey retains its original timeout/watchdog and exact coverage
    assertions. Log intermediate evidence even if the outer watchdog terminates.
    """
    status_id = registry.async_get_entity_id(
        "sensor", "deltasol", f"{entry.entry_id}_configuration_discovery_status"
    )
    progress_id = registry.async_get_entity_id(
        "sensor", "deltasol", f"{entry.entry_id}_configuration_discovery_progress"
    )
    assert status_id and progress_id
    previous = hass.states.get(status_id)
    assert previous is not None, phase
    initial_count = 0 if button else previous.attributes.get("scanned_count", 0)
    control_id = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
    control = hass.states.get(control_id) if control_id else None
    observation = control.attributes.get("last_observed_at") if control else None
    renewals = 0
    trace = [] if trace is None else trace
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    started = time.monotonic()
    last_report = started - 5
    sampled_at = started
    wait_seconds = Counter()
    budget_wait_seconds = 0.0
    cooldown_wait_seconds = 0.0
    relay = vbus_owner(entry.runtime_data)
    assert relay is not None
    health = relay.api.parameter_transport_health() or {}
    if session_cursor is None:
        session_cursor = health.get("sessions", 0)
    priority_service = {}
    receipt_gaps = 0
    if Peer.cadence_trace is None:
        Peer.cadence_trace = trace
    else:
        assert Peer.cadence_trace is trace
    count = initial_count
    try:
        if button:
            await hass.services.async_call(
                "button", "press", {"entity_id": button}, blocking=True
            )
        while True:
            status = hass.states.get(status_id)
            progress = hass.states.get(progress_id)
            assert status and progress
            count = status.attributes.get("scanned_count", 0)
            observed_at = time.monotonic()
            sample_seconds = max(0.0, observed_at - sampled_at)
            performance = relay.runtime.performance_test
            timing_samples = [
                performance._timing_sample(sample) for sample in performance.samples
            ]
            timing_samples = [sample for sample in timing_samples if sample]
            timing_report = performance.latest or {}
            calibration = {
                "active": performance.active,
                "requested": performance.requested,
                "commissioning_status": performance.commissioning_status,
                "wait_reason": performance.wait_reason,
                "sample_count": len(performance.samples),
                "valid_timing_samples": len(timing_samples),
                "candidate_gaps": sorted(
                    {sample["candidate"] for sample in timing_samples}
                ),
                "latest_status": timing_report.get("status"),
                "latest_reason": timing_report.get("reason"),
                "applied_profile": bool(
                    (relay.api.parameter_timing() or {}).get("report")
                ),
            }
            wait_reason = status.attributes.get("grant_wait_reason")
            load_wait = relay.api.parameter_load_wait()
            cooldown = relay.api.parameter_cooldown_remaining()
            health = relay.api.parameter_transport_health() or {}
            sessions = sorted(
                (
                    row
                    for row in health.get("recent_sessions", ())
                    if type(row.get("attempt_id")) is int
                    and row["attempt_id"] > session_cursor
                ),
                key=lambda row: row["attempt_id"],
            )
            for row in sessions:
                attempt_id = row["attempt_id"]
                if attempt_id > session_cursor + 1:
                    receipt_gaps += attempt_id - session_cursor - 1
                session_cursor = attempt_id
                record_priority_service(priority_service, row)
            if wait_reason and not Peer.owner.locked():
                wait_seconds[wait_reason] += sample_seconds
                if wait_reason == "transport_wait" and load_wait > 0:
                    budget_wait_seconds += sample_seconds
                if wait_reason == "transport_wait" and cooldown > 0:
                    cooldown_wait_seconds += sample_seconds
            sampled_at = observed_at
            control = hass.states.get(control_id) if control_id else None
            current = control.attributes.get("last_observed_at") if control else None
            if observation and current and current > observation:
                renewals += 1
            observation = current or observation
            assert count >= initial_count, (phase, status.state, count, initial_count)
            if status.state == "complete" and float(progress.state) == 100:
                assert count == len(qualification_fixture_names()), (phase, count)
                break
            assert status.state not in (
                "incomplete",
                "paused",
                "awaiting_controller",
            ), (phase, status.state, status.attributes.get("last_error"))
            if time.monotonic() - last_report >= 5:
                completed = [row for row in trace if row["end"] is not None]
                occupied = [
                    row["end"] - row["start"]
                    for row in completed
                    if row["end"] >= row["start"]
                ]
                print(
                    "NATIVE_CAPTURE progress "
                    f"phase={phase} elapsed={time.monotonic() - started:.1f}s "
                    f"status={status.state} scanned={count} "
                    f"progress={progress.state} "
                    f"released_peer_grants={len(completed)} "
                    "peer_read_responses="
                    f"{sum(len(row['read_responses']) for row in completed)} "
                    f"remaining_candidates="
                    f"{max(0, len(qualification_fixture_names()) - count)} "
                    f"peer_occupied_seconds={sum(occupied):.1f} "
                    f"mean_grant_seconds="
                    f"{sum(occupied) / len(occupied) if occupied else 0:.2f} "
                    f"max_grant_seconds={max(occupied, default=0):.2f} "
                    f"selected_control_timestamp_renewals={renewals} "
                    f"capture_wait_reason={wait_reason} "
                    f"sampled_capture_wait_seconds={dict(wait_seconds)} "
                    f"sampled_budget_wait_seconds={budget_wait_seconds:.1f} "
                    f"sampled_cooldown_wait_seconds={cooldown_wait_seconds:.1f} "
                    f"load_wait_remaining={load_wait:.2f} "
                    f"cooldown_remaining={cooldown:.2f} "
                    f"calibration={calibration} "
                    "receipts_by_priority="
                    f"{priority_service_summary(priority_service, receipt_gaps)} "
                    f"unseen_receipts={receipt_gaps} "
                    f"error={status.attributes.get('last_error')}",
                    flush=True,
                )
                last_report = time.monotonic()
            await asyncio.sleep(0.2)
        if button and count > initial_count:
            # Progress must be backed by released physical reads, not a local
            # offset or an implementation-specific scheduling counter.
            assert any(row["end"] and row["read_responses"] for row in trace), phase
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        print(
            f"NATIVE_CAPTURE {phase} PASS scanned={count} "
            f"released_peer_grants={sum(row['end'] is not None for row in trace)} "
            f"selected_control_timestamp_renewals={renewals} "
            f"receipts_by_priority="
            f"{priority_service_summary(priority_service, receipt_gaps)} "
            f"unseen_receipts={receipt_gaps} "
            f"elapsed={time.monotonic() - started:.1f}s",
            flush=True,
        )
    finally:
        Peer.cadence_trace = None


async def representative_archive_refresh(hass, entry, registry, directory, button):
    """Measure and verify one complete exact-catalogue native discovery."""
    archive = directory / "deltasol" / "BXPLUS_2.08.zip"
    archive.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile("/reference/BXPLUS_2.08.zip", archive)

    def entity(name):
        uid = f"isolated-gateway_7112_{name}_configuration"
        result = registry.async_get_entity_id("select", "deltasol", uid)
        assert result, name
        return result

    # Only idle peer pacing is accelerated. Every native operation, layout
    # check, physical protocol frame, readback and assertion stays real.
    with (
        qualification_capture_filter(),
        patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 0.05),
        patch("custom_components.deltasol.DISCOVERY_BATCH_GAP_SECONDS", 0.02),
    ):
        # The existing 300s setup/discovery and 240s inventory limits remain.
        # Return only after real capture, full convergence and native assertions.
        async with asyncio.timeout(300):
            phase_started = time.monotonic()
            assert await hass.config_entries.async_reload(entry.entry_id), (
                entry.state,
                entry.reason,
            )
            await await_parameter_start(entry)
            runtime = entry.runtime_data
            if runtime.auto_start_task:
                await runtime.auto_start_task
            assert runtime.capture is None
            assert runtime.checkpoint_error == "checkpoint_incompatible"
            reload_ready = time.monotonic()
            await independent_inventory_recovery(hass, entry)
            recovery_ready = time.monotonic()
            await observe_capture_completion(
                hass, entry, registry, phase="manual_archive", button=button
            )
            # Join persistence after externally observed completion.
            if runtime.capture_task:
                await runtime.capture_task
            assert runtime.capture.status == "complete"
            expected_names = qualification_fixture_names()
            captured_names = {d.name for d in runtime.capture.candidates}
            assert runtime.capture.offset == len(expected_names), (
                runtime.capture.offset,
                len(expected_names),
                sorted(captured_names - expected_names),
                sorted(expected_names - captured_names),
                runtime.capture.summary(),
            )
            assert captured_names == expected_names
            assert len(runtime.capture.catalog.definitions) == 15680
            relay = vbus_owner(runtime)
            before = Peer.sessions
            peer_grants_before = Peer.grants
            transport_before = relay.api.parameter_transport_health()
            mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
            started = time.monotonic()
            # Measure the actual native refresh, including the failing case.
            # Inclusive stage times can overlap; do not sum them as CPU time.
            from contextlib import asynccontextmanager
            from contextvars import ContextVar

            import custom_components.deltasol as integration
            from custom_components.deltasol import (
                configuration_entity,
                parameters,
                sensor,
            )
            from custom_components.deltasol.configuration_entity import (
                ConfigurationEntity,
            )
            from custom_components.deltasol.select import DeltasolRelaySelect

            calls = Counter()
            elapsed = Counter()
            notifications = Counter()
            priority_service = {}
            receipt_cursor = transport_before["sessions"]
            receipt_gaps = 0
            slot_observations = []
            budget_wait_started = {}
            slot_context = ContextVar(f"archive_slot_{id(relay)}", default=None)
            original_physical_grant = relay._async_physical_grant
            original_slot = parameters.parameter_read_slot
            original_candidate_cost = relay.api.parameter_candidate_cost
            original_load_wait = relay.api.parameter_load_wait
            original_cooldown_remaining = relay.api.parameter_cooldown_remaining
            original_due_measurements = relay._due_measurement_plans
            original_fetch_snapshot = relay.telemetry._async_fetch_snapshot
            offered_measurement_members = {}
            offered_measurement_demand = {}
            http_satisfied_measurements = {}
            measurement_results_by_plan = {}
            source_snapshot_count = 0
            last_due_snapshot = {"snapshot": None, "members": {}}
            original_async_refresh = relay.async_refresh
            refresh_calls = 0
            refresh_elapsed = 0.0
            refresh_max_seconds = 0.0
            refresh_grants = Counter()

            def observed_candidate_cost(identity):
                result = original_candidate_cost(identity)
                observation = slot_context.get()
                if observation is not None:
                    observation["plan_identity"] = identity
                return result

            def observed_load_wait(*args, **kwargs):
                result = original_load_wait(*args, **kwargs)
                observation = slot_context.get()
                if observation is not None:
                    observation["budget_delay"] = max(
                        observation["budget_delay"], result or 0
                    )
                return result

            def observed_cooldown_remaining(*args, **kwargs):
                result = original_cooldown_remaining(*args, **kwargs)
                observation = slot_context.get()
                if observation is not None:
                    observation["cooldown_delay"] = max(
                        observation["cooldown_delay"], result or 0
                    )
                return result

            def observed_due_measurements(*args, **kwargs):
                nonlocal last_due_snapshot
                result = original_due_measurements(*args, **kwargs)
                plans, missing, _ = result
                if kwargs.get("http_failed") or relay.data is None:
                    return result
                catalog = args[2] if len(args) > 2 else kwargs.get("catalog")
                promoted = relay._promoted_measurements(
                    missing, retries=kwargs.get("retries")
                )
                members = {}
                for key, plan in missing.items():
                    observation = relay.telemetry.telemetry_observations.get(key)
                    if observation is None:
                        continue
                    priority = "P1" if key in promoted else "P2"
                    identity = repr((key, plan, observation))
                    offered_measurement_members.setdefault(priority, set()).add(
                        identity
                    )
                    offered_measurement_demand.setdefault(priority, {})[identity] = {
                        "kind": plan[0],
                        "components": [
                            {"name": name, "index": index} for name, index in plan[1]
                        ],
                        "observation_time": (
                            observation[1].isoformat()
                            if observation[1] is not None
                            else None
                        ),
                    }
                    members[key] = {
                        "identity": identity,
                        "plan": plans[key],
                        "observation": observation,
                        "catalog": catalog,
                        "priority": priority,
                    }
                last_due_snapshot = {"snapshot": relay.data, "members": members}
                return result

            async def observed_fetch_snapshot(*args, **kwargs):
                nonlocal source_snapshot_count
                demand = last_due_snapshot
                snapshot = relay.data
                before = relay.api.parameter_transport_health() or {}
                data = await original_fetch_snapshot(*args, **kwargs)
                if data is not None:
                    source_snapshot_count += 1
                after = relay.api.parameter_transport_health() or {}
                if (
                    data is None
                    or snapshot is None
                    or demand["snapshot"] is not snapshot
                    or relay.data is not snapshot
                    or before.get("sessions") != after.get("sessions")
                    or before.get("active_session_started_at") is not None
                    or after.get("active_session_started_at") is not None
                    or integration.find_profile(integration.device_inventory(data))[1]
                    != snapshot.controller
                ):
                    return data
                for key, member in demand["members"].items():
                    previous = member["observation"]
                    current = relay.telemetry.telemetry_observations.get(key)
                    if current == previous:
                        continue
                    if (
                        parameters.telemetry_read_observation(
                            member["plan"],
                            data,
                            previous[0].unit,
                            member["catalog"],
                        )
                        is None
                    ):
                        continue
                    http_satisfied_measurements.setdefault(member["priority"], {})[
                        member["identity"]
                    ] = tuple(member["plan"][1])
                return data

            @asynccontextmanager
            async def observed_read_slot(*args, **kwargs):
                observation = {
                    "budget_delay": 0.0,
                    "cooldown_delay": 0.0,
                }
                token = slot_context.set(observation)
                wait_started = time.monotonic()
                try:
                    async with original_slot(*args, **kwargs) as admitted:
                        finished_wait = time.monotonic()
                        observation["admitted"] = bool(admitted)
                        observation["wait_seconds"] = finished_wait - wait_started
                        identity = observation.get("plan_identity")
                        try:
                            hash(identity)
                        except TypeError:
                            identity = None
                        if (
                            identity is not None
                            and observation["budget_delay"] > 0
                            and not admitted
                        ):
                            budget_wait_started.setdefault(identity, wait_started)
                        elif (
                            identity is not None
                            and admitted
                            and identity in budget_wait_started
                        ):
                            observation["protected_budget_wait_seconds"] = (
                                finished_wait - budget_wait_started.pop(identity)
                            )
                        yield admitted
                finally:
                    slot_context.reset(token)
                    slot_observations.append(observation)

            async def observed_physical_grant(*args, **kwargs):
                nonlocal receipt_cursor, receipt_gaps
                result = None
                new_receipts = []
                try:
                    result = await original_physical_grant(*args, **kwargs)
                    return result
                finally:
                    health = relay.api.parameter_transport_health() or {}
                    for receipt in sorted(
                        health.get("recent_sessions", ()),
                        key=lambda row: row.get("attempt_id", 0),
                    ):
                        attempt_id = receipt.get("attempt_id", 0)
                        if attempt_id <= receipt_cursor:
                            continue
                        if attempt_id > receipt_cursor + 1:
                            receipt_gaps += attempt_id - receipt_cursor - 1
                        record_priority_service(priority_service, receipt)
                        new_receipts.append(receipt)
                        receipt_cursor = attempt_id
                    measurement_receipts = [
                        receipt
                        for receipt in new_receipts
                        if receipt.get("request_kind")
                        in ("measurement", "promoted_measurement")
                    ]
                    if measurement_receipts:
                        identities = {
                            receipt["plan_identity"][0]
                            for receipt in measurement_receipts
                            if isinstance(receipt.get("plan_identity"), tuple)
                            and receipt["plan_identity"]
                            and isinstance(receipt["plan_identity"][0], str)
                        }
                        for identity in identities:
                            stats = measurement_results_by_plan.setdefault(
                                identity,
                                {
                                    "operations": 0,
                                    "physical_grants": 0,
                                    "none_results": 0,
                                    "result_types": Counter(),
                                    "returned_names": Counter(),
                                    "returned_statuses": Counter(),
                                },
                            )
                            stats["operations"] += 1
                            stats["physical_grants"] += sum(
                                receipt.get("physical_grants", 0)
                                for receipt in measurement_receipts
                                if isinstance(receipt.get("plan_identity"), tuple)
                                and receipt["plan_identity"]
                                and receipt["plan_identity"][0] == identity
                            )
                            stats["none_results"] += int(result is None)
                            stats["result_types"][type(result).__name__] += 1
                            if isinstance(result, dict):
                                stats["returned_names"].update(
                                    str(name) for name in result
                                )
                                stats["returned_statuses"].update(
                                    str(
                                        getattr(
                                            observation,
                                            "status",
                                            type(observation).__name__,
                                        )
                                    )
                                    for observation in result.values()
                                )

            async def observed_async_refresh(*args, **kwargs):
                nonlocal refresh_calls, refresh_elapsed, refresh_max_seconds
                started_at = time.monotonic()
                grants_before_refresh = Peer.grants
                try:
                    return await original_async_refresh(*args, **kwargs)
                finally:
                    elapsed_seconds = time.monotonic() - started_at
                    refresh_calls += 1
                    refresh_elapsed += elapsed_seconds
                    refresh_max_seconds = max(refresh_max_seconds, elapsed_seconds)
                    refresh_grants[Peer.grants - grants_before_refresh] += 1

            def admission_wait_summary(finished):
                completed_budget_wait = sum(
                    row.get("protected_budget_wait_seconds", 0)
                    for row in slot_observations
                )
                outstanding = sum(
                    max(0, finished - started_at)
                    for started_at in budget_wait_started.values()
                )
                load_deferrals = sum(
                    row.get("admitted") is False and row["budget_delay"] > 0
                    for row in slot_observations
                )
                cooldown_wait = sum(
                    min(row.get("wait_seconds", 0), row["cooldown_delay"])
                    for row in slot_observations
                    if row.get("admitted")
                    and row["cooldown_delay"] > 0
                    and row["budget_delay"] <= 0
                )
                admitted_load_wait = sum(
                    min(row.get("wait_seconds", 0), row["budget_delay"])
                    for row in slot_observations
                    if row.get("admitted") and row["budget_delay"] > 0
                )
                return {
                    "slot_attempts": len(slot_observations),
                    "admitted": sum(
                        row.get("admitted") is True for row in slot_observations
                    ),
                    "deferred": sum(
                        row.get("admitted") is False for row in slot_observations
                    ),
                    "budget_deferrals": load_deferrals,
                    "max_candidate_budget_delay_seconds": round(
                        max(
                            (row["budget_delay"] for row in slot_observations),
                            default=0,
                        ),
                        3,
                    ),
                    "protected_budget_wait_seconds": round(
                        completed_budget_wait + outstanding, 3
                    ),
                    "protected_budget_waits_outstanding": len(budget_wait_started),
                    "admitted_load_wait_seconds": round(admitted_load_wait, 3),
                    "cooldown_only_wait_seconds": round(cooldown_wait, 3),
                    "admission_call_wait_seconds": round(
                        sum(row.get("wait_seconds", 0) for row in slot_observations),
                        3,
                    ),
                }

            def measured(owner, name):
                original = getattr(owner, name)
                label = (
                    f"{owner.__name__}.{name}"
                    if name
                    in (
                        "_handle_coordinator_update",
                        "_reconcile_meter_owner",
                        "_control_projection",
                        "async_write_ha_state",
                    )
                    else name
                )

                def run(*args, **kwargs):
                    tick = time.perf_counter()
                    if owner is relay and name == "async_update_listeners":
                        notifications[
                            "deferred" if relay.defer_inventory_projection else "full"
                        ] += 1
                    try:
                        return original(*args, **kwargs)
                    finally:
                        calls[label] += 1
                        elapsed[label] += time.perf_counter() - tick

                return run

            original_job = parameters.run_parameter_job

            async def measured_job(*args, **kwargs):
                tick = time.perf_counter()
                try:
                    return await original_job(*args, **kwargs)
                finally:
                    calls["run_parameter_job"] += 1
                    elapsed["run_parameter_job"] += time.perf_counter() - tick

            trace = []
            initial_grant_active = Peer.owner.locked()
            assert Peer.cadence_trace is None
            Peer.cadence_trace = trace
            refresh_completed = False
            try:
                with ExitStack() as stack:
                    stack.enter_context(
                        patch.object(
                            relay, "_async_physical_grant", observed_physical_grant
                        )
                    )
                    stack.enter_context(
                        patch.object(relay, "async_refresh", observed_async_refresh)
                    )
                    stack.enter_context(
                        patch.object(
                            parameters, "parameter_read_slot", observed_read_slot
                        )
                    )
                    stack.enter_context(
                        patch.object(
                            integration, "parameter_read_slot", observed_read_slot
                        )
                    )
                    stack.enter_context(
                        patch.object(
                            relay.api,
                            "parameter_candidate_cost",
                            observed_candidate_cost,
                        )
                    )
                    stack.enter_context(
                        patch.object(
                            relay.api, "parameter_load_wait", observed_load_wait
                        )
                    )
                    stack.enter_context(
                        patch.object(
                            relay.api,
                            "parameter_cooldown_remaining",
                            observed_cooldown_remaining,
                        )
                    )
                    stack.enter_context(
                        patch.object(
                            relay, "_due_measurement_plans", observed_due_measurements
                        )
                    )
                    stack.enter_context(
                        patch.object(
                            relay.telemetry,
                            "_async_fetch_snapshot",
                            observed_fetch_snapshot,
                        )
                    )
                    stack.enter_context(
                        patch.object(parameters, "run_parameter_job", measured_job)
                    )
                    for owner, names in (
                        (
                            parameters,
                            (
                                "selector_read_plan",
                                "selector_read_turn",
                                "inventory_rotation",
                                "native_hardware_preference_layout",
                            ),
                        ),
                        (
                            parameters.RelayDiscovery,
                            (
                                "native_functions",
                                "native_readable_preferences",
                                "native_observed_setting_names",
                                "native_preference_contracts",
                            ),
                        ),
                        (relay, ("async_update_listeners",)),
                        (
                            sensor,
                            ("controller_discovery_summary", "native_function_devices"),
                        ),
                        (sensor.NativeFunctionSensor, ("_publish_inventory",)),
                        (
                            configuration_entity,
                            ("native_function_device_plan", "current_function_device"),
                        ),
                        (
                            ConfigurationEntity,
                            (
                                "_handle_coordinator_update",
                                "_reconcile_meter_owner",
                                "_control_projection",
                                "async_write_ha_state",
                            ),
                        ),
                        (
                            DeltasolRelaySelect,
                            ("_handle_coordinator_update", "async_write_ha_state"),
                        ),
                    ):
                        for name in names:
                            stack.enter_context(
                                patch.object(owner, name, measured(owner, name))
                            )
                    await refresh_external_inventory(relay)
                    refresh_completed = True
                    drain_started = time.monotonic()
                    drain_loop = asyncio.get_running_loop()
                    qualification_task = asyncio.current_task()

                    def report_pending_tasks():
                        pending = []
                        for task in asyncio.all_tasks(drain_loop):
                            if task is qualification_task or task.done():
                                continue
                            stack = task.get_stack(limit=1)
                            frame = stack[-1] if stack else None
                            coroutine = task.get_coro()
                            pending.append(
                                {
                                    "name": task.get_name(),
                                    "coroutine": getattr(
                                        coroutine,
                                        "__qualname__",
                                        type(coroutine).__name__,
                                    ),
                                    "location": (
                                        {
                                            "file": Path(frame.f_code.co_filename).name,
                                            "line": frame.f_lineno,
                                            "function": frame.f_code.co_name,
                                        }
                                        if frame is not None
                                        else None
                                    ),
                                }
                            )
                        pending.sort(
                            key=lambda row: (
                                row["name"],
                                row["coroutine"],
                                row["location"]["line"] if row["location"] else 0,
                            )
                        )
                        print(
                            "DEVELOPER_DISCOVERY_DRAIN_PENDING "
                            + json.dumps(
                                {
                                    "elapsed_seconds": round(
                                        time.monotonic() - drain_started, 3
                                    ),
                                    "task_count": len(pending),
                                    "tasks": pending[:24],
                                },
                                sort_keys=True,
                            ),
                            flush=True,
                        )

                    drain_watch = drain_loop.call_later(20, report_pending_tasks)
                    print("DEVELOPER_DISCOVERY_DRAIN start", flush=True)
                    try:
                        await hass.async_block_till_done()
                    finally:
                        drain_watch.cancel()
                    print(
                        "DEVELOPER_DISCOVERY_DRAIN complete "
                        f"elapsed={time.monotonic() - drain_started:.3f}s",
                        flush=True,
                    )
            finally:
                Peer.cadence_trace = None
                finished = time.monotonic()
                wire = archive_wire_summary(trace, started, finished)
                selector_plan = relay.data.selector_plan
                unattempted_selectors = (
                    sorted(
                        name
                        for name, _ in selector_plan.selectors
                        if name not in relay.data.selector_hints
                    )
                    if selector_plan is not None
                    else None
                )
                wire["initial_grant_active"] = initial_grant_active
                wire["untraced_grants"] = max(
                    0, Peer.grants - peer_grants_before - len(trace)
                )
                print(
                    "DEVELOPER_DISCOVERY_STAGE_COST "
                    + json.dumps(
                        {
                            "wall_seconds": round(finished - started, 3),
                            "refresh_completed": refresh_completed,
                            "phase_seconds": {
                                "reload_and_ready": round(
                                    reload_ready - phase_started, 3
                                ),
                                "native_recovery": round(
                                    recovery_ready - reload_ready, 3
                                ),
                                "capture": round(started - recovery_ready, 3),
                                "archive_refresh_and_drain": round(
                                    finished - started, 3
                                ),
                            },
                            "stages": {
                                name: {
                                    "calls": count,
                                    "inclusive_seconds": round(elapsed[name], 4),
                                }
                                for name, count in sorted(calls.items())
                            },
                            "selectors": relay.data.selector_coverage,
                            "controls": len(relay.data.configuration),
                            "inventory": {
                                "cursor": relay.data.inventory_cursor,
                                "pending_names": sorted(
                                    (relay.data.inventory_pending or ((), None))[0]
                                ),
                                "hardware_pending": relay.data.hardware_pending,
                                "last_full_attempt": (
                                    relay._last_full_attempt is not None
                                ),
                                "attempted_properties": sorted(
                                    relay.data.inventory_attempted
                                ),
                                "failed_objects": relay.data.failed_objects,
                                "live_names": sorted(
                                    cap.setting.name
                                    for cap in relay.data.configuration.values()
                                ),
                                "retained_names": sorted(
                                    cap.setting.name
                                    for cap, _ in relay.data.retained_settings.values()
                                ),
                                "property_reasons": relay.data.property_reasons,
                                "retry_counts": relay.data.retry_counts,
                            },
                            "connections": Peer.sessions - before,
                            "grants": Peer.grants - peer_grants_before,
                            "notifications": dict(notifications),
                            "source_reduction": {
                                "successful_http_snapshots": source_snapshot_count,
                                "offered_measurement_members_by_priority": {
                                    priority: len(members)
                                    for priority, members in sorted(
                                        offered_measurement_members.items()
                                    )
                                },
                                "offered_measurement_demand": {
                                    priority: list(members.values())
                                    for priority, members in sorted(
                                        offered_measurement_demand.items()
                                    )
                                },
                                "http_satisfied_measurement_members_by_priority": {
                                    priority: len(members)
                                    for priority, members in sorted(
                                        http_satisfied_measurements.items()
                                    )
                                },
                                "satisfied_plan_components_by_priority": {
                                    priority: sum(
                                        len(components)
                                        for components in members.values()
                                    )
                                    for priority, members in sorted(
                                        http_satisfied_measurements.items()
                                    )
                                },
                            },
                            "measurement_results_by_plan": {
                                identity: {
                                    "operations": stats["operations"],
                                    "physical_grants": stats["physical_grants"],
                                    "none_results": stats["none_results"],
                                    "result_types": dict(stats["result_types"]),
                                    "returned_names": dict(stats["returned_names"]),
                                    "returned_statuses": dict(
                                        stats["returned_statuses"]
                                    ),
                                }
                                for identity, stats in sorted(
                                    measurement_results_by_plan.items()
                                )
                            },
                            "grant_service": priority_service_summary(
                                priority_service, receipt_gaps
                            ),
                            "admission_wait": admission_wait_summary(finished),
                            "coordinator_refreshes": {
                                "calls": refresh_calls,
                                "cumulative_wall_seconds": round(refresh_elapsed, 3),
                                "max_call_seconds": round(refresh_max_seconds, 3),
                                "physical_grants_per_call": dict(refresh_grants),
                            },
                            "unattempted_selectors": unattempted_selectors,
                            "wire": wire,
                        },
                        sort_keys=True,
                    ),
                    flush=True,
                )
            full_sessions = Peer.sessions - before
            transport_after = relay.api.parameter_transport_health()
            delta = {
                key: transport_after[key] - transport_before[key]
                for key in (
                    "sessions",
                    "tcp_connections",
                    "lookup_requests",
                    "read_requests",
                    "lookup_cache_hits",
                )
            }
            print(
                f"DEVELOPER_PERFORMANCE archive transport {delta} "
                f"elapsed={time.monotonic() - started:.2f}s (accelerated peer)",
                flush=True,
            )
            assert relay.last_update_success
            # Record actual full-scan cost for this fixture. The current
            # checksum-pinned predecessor, not a historical 141-grant run,
            # supplies comparative performance evidence in qualification.
            assert full_sessions > 0, full_sessions
            assert len(relay.data.configuration) >= 184, len(relay.data.configuration)
            assert relay._configuration_catalog().matches(ADDRESS, CHANGESET)
            # The measured full scan includes the hardware continuation.
            assert not relay.data.hardware_pending
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
            # A settled inventory is reused in ordinary refreshes. Observe
            # actual planner calls instead of forcing an artificial deadline.
            settled = relay._last_full_attempt
            assert settled is not None
            retained = set(relay.data.configuration)
            assert not relay.data.cached_selectors
            assert relay.data.selector_coverage["pending"] == 0
            before = Peer.sessions
            with patch.object(
                parameters, "selector_read_turn", wraps=parameters.selector_read_turn
            ) as selector_turn:
                for _ in range(2):
                    await relay.async_refresh()
                    assert relay.last_update_success
                selector_turn.assert_not_called()
            assert relay._last_full_attempt == settled
            assert retained <= relay.data.configuration.keys()
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
            print(
                "NATIVE_INVENTORY steady-state PASS "
                f"grants={Peer.sessions - before} controls={len(retained)}",
                flush=True,
            )
            # Inspect the actual HA discovery entity, not a reconstruction of
            # the controller profile. The independent peer supplies A1's role.
            discovery = registry.async_get_entity_id(
                "sensor", "deltasol", f"{entry.entry_id}_configuration_discovery_status"
            )
            assert discovery, "Missing native hardware discovery entity"
            hardware = hass.states.get(discovery).attributes["hardware_discovery"]
            assert_native_function_completion(hardware["native_function_inventory"])
            coverage = hardware["hardware_coverage"]
            # Exact archive: 312 registry descriptors plus 45 switch states.
            # Native-only inversion words do not establish physical ports.
            assert coverage["inputs"]["definitions_verified"] == 357, coverage
            assert coverage["inputs"]["read_candidates_verified"] == 212, coverage
            assert coverage["outputs"]["expected"] == 49, coverage
            assert coverage["modules"]["expected"] == 10, coverage
            assert coverage["inputs"]["attempted"] == 212, coverage
            assert coverage["outputs"]["attempted"] == 49, coverage
            assert coverage["modules"]["attempted"] == 10, coverage
            assert coverage["status"] in ("observed", "unresolved"), coverage
            # Reconcile the independent peer's full native registry exactly:
            # virtual and unmapped slots cannot be counted as physical ports.
            for registry_kind in ("modules", "outputs", "inputs"):
                parts = [
                    group["registry_coverage"][registry_kind]
                    for group in hardware["groups"].values()
                ] + [coverage["without_physical_mapping"][registry_kind]]
                for metric in (
                    "expected",
                    "attempted",
                    "read",
                    "unresolved",
                    "pending",
                ):
                    assert (
                        sum(row[metric] for row in parts)
                        == coverage[registry_kind][metric]
                    ), (registry_kind, metric, parts)
                if registry_kind == "inputs":
                    assert (
                        sum(row["definitions_verified"] for row in parts)
                        == coverage[registry_kind]["definitions_verified"]
                    ), parts
            analog = hardware["output_registry"]["analog/A1"]
            assert analog["status"] == "read" and analog["raw_role"] == 7, analog
            assert analog["physical_port"] == "output/A", analog
            assert analog["observed_at"], analog
            # A separate registry observation must not suppress the typed
            # entity that owns the live manual read and guarded command.
            analog_manual = entity("Ausgang_Regler_A1_Handbetrieb")
            assert hass.states.get(analog_manual).state == "Auto"
            for slot, name, index in (
                ("S17", "SensorGrundfosAnalog_Regler_S17_Type", 737),
                ("S18", "SensorGrundfosAnalog_Regler_S18_Type", 743),
                ("S21", "SensorFlowrotor_Regler_S21_Type", 759),
            ):
                candidate = hardware["input_registry"][f"controller/{slot}"]
                assert candidate["physical_port"] is None, candidate
                definition = candidate["definitions"][name]
                assert definition["index"] == index, definition
                assert definition["observed_at"], definition
            virtual_input = hardware["input_registry"]["virtual/Hk1"]
            virtual_output = hardware["output_registry"]["virtual/R1"]
            assert virtual_input["physical_port"] is None, virtual_input
            assert virtual_output["physical_address"] is None, virtual_output
            assert virtual_output["status"] == "read", virtual_output
            assert virtual_output["raw_role"] == 0x103, virtual_output
            possible = virtual_input["definitions"]["Sensor_Virtuell_Hk1_Moeglich"]
            assert possible["status"] == "read", possible
            assert possible["availability_status"] == "possible", possible
            assert possible["observed_at"], possible
            assert hardware["groups"]["controller"]["virtual_port_inventory"] in (
                "unresolved",
                "observed",
            ), hardware["groups"]["controller"]
            print(f"NATIVE_HARDWARE_DISCOVERY {coverage}", flush=True)
            activity = entity("Anlage_Wf1_Aktiviert_Modus")
            heating = entity("Heizung_Heizkreis1_Betriebsart")
            circulation = entity("Heizung_Wf1_Aktiviert_Modus")
            assert hass.states.get(activity).state == "Activated"
            assert hass.states.get(heating).state == "Auto"
            assert hass.states.get(circulation).state == "Activated"
            print(
                f"DEVELOPER_PERFORMANCE archive full refresh sessions={full_sessions} "
                f"controls={len(relay.data.configuration)}",
                flush=True,
            )

            print("DEVELOPER_ARCHIVE_PHASE setup/discovery PASS", flush=True)
            return full_sessions


async def representative_archive_actions(
    hass, entry, registry, full_sessions, normal_read_gap
):
    """Continue the same observed live archive with dependencies and rotation."""
    from homeassistant.exceptions import HomeAssistantError

    from custom_components import deltasol

    assert type(full_sessions) is int and full_sessions > 0
    runtime = entry.runtime_data
    relay = vbus_owner(runtime)
    assert relay.last_update_success
    assert runtime.capture and runtime.capture.status == "complete"
    assert runtime.capture.catalog.matches(ADDRESS, CHANGESET)
    assert len(relay.data.configuration) >= 184
    discovery = registry.async_get_entity_id(
        "sensor", "deltasol", f"{entry.entry_id}_configuration_discovery_status"
    )
    assert discovery and hass.states.get(discovery)

    def entity(name):
        uid = f"isolated-gateway_7112_{name}_configuration"
        result = registry.async_get_entity_id("select", "deltasol", uid)
        assert result, name
        return result

    async def select_option(target, option):
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": target, "option": option},
            blocking=True,
        )

    activity = entity("Anlage_Wf1_Aktiviert_Modus")
    heating = entity("Heizung_Heizkreis1_Betriebsart")
    circulation = entity("Heizung_Wf1_Aktiviert_Modus")
    analog_manual = entity("Ausgang_Regler_A1_Handbetrieb")
    assert hass.states.get(activity).state == "Activated"
    assert hass.states.get(heating).state == "Auto"
    assert hass.states.get(circulation).state == "Activated"
    assert hass.states.get(analog_manual).state == "Auto"
    # Preserve the measured full scan, the existing independent dependency
    # and rotation deadlines, and production cooldown inside the tested journeys.
    with (
        qualification_capture_filter(),
        patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 0.05),
        patch("custom_components.deltasol.DISCOVERY_BATCH_GAP_SECONDS", 0.02),
    ):
        async with asyncio.timeout(300) as archive_watchdog:
            phase_started = time.monotonic()

            # Archive-specific restoration and production-pacing checks.
            # The general partial-readback journey runs on the packaged upgrade.
            async def dependency(label, action, *args, **kwargs):
                tick = time.monotonic()
                completed = False
                try:
                    result = await action(*args, **kwargs)
                    completed = True
                    return result
                finally:
                    now = time.monotonic()
                    print(
                        "DEVELOPER_ARCHIVE_DEPENDENCY "
                        + json.dumps(
                            {
                                "journey": label,
                                "completed": completed,
                                "seconds": round(now - tick, 3),
                                "aggregate_seconds": round(now - phase_started, 3),
                            }
                        ),
                        flush=True,
                    )

            await dependency(
                "solar_assignment",
                native_solar_assignment_dependencies,
                hass,
                registry,
                entry,
            )
            await dependency(
                "solar_topology",
                native_solar_topology_dependencies,
                hass,
                registry,
                entry,
            )
            await dependency(
                "heating_room", native_heating_room_dependencies, hass, registry, entry
            )
            await dependency(
                "hqm", native_hqm_dependencies, hass, registry, restore=True
            )
            await dependency(
                "hqm_owner", native_dashboard_hqm_owner, hass, registry, entry
            )
            await dependency(
                "unit", native_unit_dependencies, hass, registry, restore=True
            )
            await dependency(
                "weekly",
                native_weekly_dependencies,
                hass,
                registry,
                entry,
                restore=True,
            )
            started = time.monotonic()
            before = relay.api.parameter_transport_health()["sessions"]
            with patch(
                "custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 1.5
            ):
                durations = await dependency(
                    "pump", native_pump_dependencies, hass, registry, restore=True
                )
            grants = relay.api.parameter_transport_health()["sessions"] - before
            print(
                f"DEVELOPER_VBUS sequential dependency recovery PASS grants={grants} "
                f"elapsed={time.monotonic() - started:.2f}s "
                f"action_seconds={durations} (production cooldown, loopback peer)",
                flush=True,
            )
            print("DEVELOPER_ARCHIVE_PHASE dependencies PASS", flush=True)
            archive_watchdog.reschedule(asyncio.get_running_loop().time() + 300)
            # A verified no-op must not restart the native polling timer.
            # Ordinary polling can legitimately replace its handle while the
            # wire command awaits its grant. Check the synchronous publication
            # boundary, where another coroutine cannot change that handle.
            publish = relay._publish_action

            def check_noop_publication(snapshot):
                scheduled = relay._unsub_refresh
                prior = relay.data
                deadline = relay._last_full_attempt
                publish(snapshot)
                assert relay._unsub_refresh is scheduled
                assert relay._last_full_attempt == deadline
                assert snapshot.capabilities == prior.capabilities
                assert snapshot.configuration == prior.configuration

            mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
            with patch.object(
                relay, "_publish_action", side_effect=check_noop_publication
            ) as publication:
                await select_option(heating, "Auto")
                publication.assert_called_once()
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
            assert hass.states.get(heating).state == "Auto"
            # A local scoped refresh must keep the already due full deadline.
            before = Peer.sessions
            saves = Peer.saves
            # An overdue periodic scan must not replace a local action.
            with patch.object(relay, "_last_full_attempt", overdue_inventory(relay)):
                await select_option(heating, "Day")
                # Preserve the due normal refresh, irrespective of whether
                # the current measured profile enables faster scheduling.
                assert (
                    0
                    < relay.update_interval.total_seconds()
                    <= deltasol.MIN_SCAN_INTERVAL
                )
            action_sessions = Peer.sessions - before
            assert hass.states.get(heating).state == "Day"
            assert Peer.settings[14014] == 1 and Peer.saves == saves + 1
            assert action_sessions < full_sessions, action_sessions
            print(
                f"DEVELOPER_PERFORMANCE overdue action PASS sessions={action_sessions}",
                flush=True,
            )
            # Run the due normal refresh before measuring the next isolated
            # action, so that its traffic is not attributed to that action.
            await relay.async_refresh()
            assert relay.last_update_success
            before = Peer.sessions
            saves = Peer.saves
            try:
                await select_option(heating, "Holiday")
            except HomeAssistantError:
                pass
            else:
                raise AssertionError("Invalid holiday mode accepted")
            rejected_sessions = Peer.sessions - before
            assert Peer.saves == saves and Peer.settings[14014] == 1
            assert hass.states.get(heating).state == "Day"
            assert rejected_sessions < full_sessions, rejected_sessions
            print(
                f"DEVELOPER_PERFORMANCE rejected action PASS sessions={rejected_sessions}",
                flush=True,
            )
            before = Peer.sessions
            await select_option(activity, "Deactivated")
            assert Peer.settings[6566] == 0
            assert hass.states.get(activity).state == "Deactivated"
            assert Peer.sessions - before < full_sessions
            await select_option(activity, "Activated")
            assert Peer.settings[6566] == 1
            assert hass.states.get(circulation).state == "Activated"
            analog_saves = (Peer.saves, Peer.bulk_saves)
            try:
                await select_option(analog_manual, "Min")
            except HomeAssistantError:
                pass
            else:
                raise AssertionError("Fixed analog output accepted Min")
            await select_option(analog_manual, "On")
            assert Peer.extra_values[2612] == 4
            assert hass.states.get(analog_manual).state == "On"
            await select_option(analog_manual, "Auto")
            assert Peer.extra_values[2612] == 2
            assert hass.states.get(analog_manual).state == "Auto"
            assert (Peer.saves, Peer.bulk_saves) == analog_saves
            print(
                "DEVELOPER_PERFORMANCE representative native actions PASS", flush=True
            )
            # Exercise a real periodic inventory cycle with the production
            # success cooldown, not a synthetic shortened bus-gap benchmark.
            # Drain foreground dependency work before starting a NEW rotation.
            # An action refresh has higher priority and is not this benchmark.
            await relay.async_refresh()
            await hass.async_block_till_done()
            expected = set(relay.data.capabilities) | set(relay.data.configuration)
            await await_native_control_recovery(relay, expected)
            # Recovery may intentionally leave a normal revalidation due.
            # Drain that existing demand; do not invalidate a second complete
            # archive just to prepare the subsequent periodic rotation. The
            # initial full scan and paired cold/restored scans remain forced.
            continuation_identity = (relay.data.controller, relay.data.changeset)
            continuation_mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
            await refresh_external_inventory(relay, continue_inventory=True)
            await hass.async_block_till_done()
            assert (
                relay.data.controller,
                relay.data.changeset,
            ) == continuation_identity
            assert expected <= (
                relay.data.capabilities.keys() | relay.data.configuration.keys()
            )
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == continuation_mutations
            assert relay.last_update_success
            assert relay._last_full_attempt is not None
            assert not relay._control_recovery and not relay._pending_relay_recovery
            assert not relay._pending_names and not relay._pending_weekly_owners
            # First observations of selectors can discover new installed
            # properties. Those grants deliberately do not consume the
            # ordinary inventory cursor. Finish the real selector bootstrap
            # before measuring a stable periodic rotation.
            known_controls = set(relay.data.configuration)
            bootstrap_before = (Peer.writes, Peer.saves, Peer.bulk_saves)
            coverage = relay.data.selector_coverage
            while coverage["pending"]:
                prior = coverage
                await relay.async_refresh()
                await hass.async_block_till_done()
                assert relay.last_update_success
                assert known_controls <= relay.data.configuration.keys()
                coverage = relay.data.selector_coverage
                # A newly established installed type extends its reference
                # scope. Actual attempts must still advance on every turn.
                assert 0 <= coverage["pending"], coverage
                assert coverage["attempted"] > prior["attempted"], coverage
                if coverage["total"] == prior["total"]:
                    assert coverage["pending"] < prior["pending"], coverage
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == bootstrap_before
            assert not relay._control_recovery and not relay._pending_relay_recovery
            assert not relay._pending_names and not relay._pending_weekly_owners
            print(
                "DEVELOPER_PERFORMANCE selector bootstrap PASS "
                f"coverage={relay.data.selector_coverage}",
                flush=True,
            )
            # RES-02/03: the actual native HA state and the optional
            # application consume the same verified controller relationships.
            # The exact published predecessor has no live relationship view.
            if hasattr(relay.data, "native_function_relationships"):
                from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_READ_ONLY
                from homeassistant.auth.permissions.const import POLICY_READ

                from custom_components.deltasol import dashboard

                native = hass.states.get(discovery).attributes["hardware_discovery"][
                    "native_function_inventory"
                ]
                collector = native["functions"]["Solar_Kol1"]
                assert collector["status"] == "configured", collector
                assert collector["primary_reference"] == 1, collector
                program = native["functions"]["Wsu1"]
                assert program["status"] == "configured", program
                assert program["initialized"] is True, program

                # The inventory is native HA functionality even without the
                # optional dashboard. Existing predecessor artifacts predate it.
                from custom_components.deltasol import sensor as native_sensor

                if hasattr(native_sensor, "NativeFunctionSensor"):
                    for slot in ("Solar_Kol1", "Wsu1", "Anlage_Wf9"):
                        uid = f"isolated-gateway_00_7112_function_{slot}_inventory"
                        entity_id = registry.async_get_entity_id(
                            "sensor", "deltasol", uid
                        )
                        assert entity_id, (slot, "Missing native function entity")
                        row = registry.async_get(entity_id)
                        state = hass.states.get(entity_id)
                        assert row.device_id and state, slot
                        assert state.state not in ("unknown", "unavailable"), slot
                        assert state.attributes["native_function_slot"] == slot
                        assert (
                            state.attributes["native_function_status"] == "configured"
                        )

                from custom_components.deltasol import parameters as native_parameters

                if hasattr(native_parameters, "bx_plus_function_status_definition"):
                    slot = "Anlage_Wf2"
                    name = slot + "_Status"
                    status = native["read_only_settings"][slot][name]
                    assert status["value"] == "Aktiv", status
                    assert status["quality"] == "read" and status["observed_at"], status
                    assert status["value_kind"] == "status", status
                    assert status["write_access"] == "not_confirmed", status
                    uid = f"isolated-gateway_00_7112_function_{slot}_inventory"
                    entity_id = registry.async_get_entity_id("sensor", "deltasol", uid)
                    state = hass.states.get(entity_id)
                    assert state and state.attributes["rpt_settings"][name] == status, (
                        status
                    )

                if hasattr(native_parameters, "bx_plus_heating_reason_definition"):
                    slot = "Heizung_Heizkreis1"
                    reason = native["read_only_settings"][slot][
                        slot + "_Betriebsstatus"
                    ]
                    assert (
                        reason["value"] == "Frostschutz" and reason["quality"] == "read"
                    ), reason
                    target = native["read_only_settings"][slot][slot + "_TVorlaufSoll"]
                    assert target["value"] == (108.5 if Peer.settings[60] else 42.5), (
                        target
                    )
                    assert target["quality"] == "read" and target["observed_at"], target
                    health = hass.states.get(discovery).attributes[
                        "hardware_discovery"
                    ]["read_only_controller_settings"]
                    assert health["SDKarte_Status_KarteVorhanden"]["value"] is True, (
                        health
                    )
                    assert (
                        health["SDKarte_Status_KarteVorhanden"]["quality"] == "read"
                    ), health
                    assert health["SDKarte_Status_Restzeit"]["value"] == 12, health
                    assert health["SDKarte_Status_Restzeit"]["quality"] == "read", (
                        health
                    )
                    assert health["SDKarte_Status_Schreibfehler"]["value"] is False, (
                        health
                    )
                    # Independent peer message flags: false, present-only and
                    # new-message cases, not inferred from HTTP error masks.
                    for ordinal, kind in enumerate(
                        (
                            "Unterbrechung",
                            "Kurzschluss",
                            "dTZuHoch",
                            "Nachtzirkulation",
                            "VlRlVertauscht",
                            "Ueberdruck",
                            "Minderdruck",
                            "Neustarts",
                            "SpeicherMaximal",
                            "Datenspeicher",
                            "Echtzeituhr",
                            "Volumenstromueberwachung",
                        )
                    ):
                        root = f"Solar_Funktionskontrolle_{kind}_Basis_"
                        for suffix, expected in (
                            ("MeldungVorhanden", ordinal % 3 != 0),
                            ("NeueMeldungVorhanden", ordinal % 3 == 2),
                        ):
                            row = health[root + suffix]
                            assert row["value"] is expected, row
                            assert row["quality"] == "read" and row["observed_at"], row
                            assert row["write_access"] == "not_confirmed", row

                def primary(rows):
                    matches = [
                        row
                        for row in rows
                        if row["parameter"] == "Solar_Kol1_Sensor1_Nr"
                    ]
                    assert len(matches) == 1, matches
                    return matches[0]

                reference = primary(native["relationships"]["Solar_Kol1"])
                assert reference["number"] == 1, reference
                assert reference["reference_quality"] == "read", reference
                assert reference["source_slot"] == "controller/S1", reference
                assert reference["source_port"] == "input/S1", reference
                assert reference["resolution"] == "native_reference_only", reference
                assert reference["source_object"] is None, reference
                # Independently observed installed roles must also survive
                # the archive/restoration path, not just the solar collector.
                for slot, sensors in (
                    ("Anlage_Wf2", (1, 2)),
                    ("Anlage_Wf5", (22, 2, 1, 22)),
                    ("Wmz1", (1, 2, 3)),
                    ("Heizung_Wf1", (1,)),
                ):
                    for number, reference_number in enumerate(sensors, 1):
                        name = f"{slot}_Sensor{number}_Nr"
                        matches = [
                            row
                            for row in native["relationships"][slot]
                            if row["parameter"] == name
                        ]
                        assert len(matches) == 1, (slot, name, matches)
                        row = matches[0]
                        assert row["number"] == reference_number, row
                        assert row["reference_quality"] == "read", row
                        expected_slot = (
                            "M1/S1"
                            if reference_number == 22
                            else f"controller/S{reference_number}"
                        )
                        assert row["source_slot"] == expected_slot, row
                        assert row["resolution"] == "native_reference_only", row
                parallel = [
                    row
                    for row in native["relationships"]["Anlage_Wf9"]
                    if row["parameter"] == "Anlage_Wf9_Bezugsrelais1_Nr"
                ]
                assert len(parallel) == 1, parallel
                assert parallel[0]["number"] == 257, parallel
                assert parallel[0]["source_slot"] == "controller/R1", parallel
                assert parallel[0]["resolution"] == "native_reference_only", parallel
                # The primary actor is a separate native relationship from
                # the encoded reference relay. Use the independent peer's
                # reciprocal actor and output evidence, not its raw actor ID.
                for slot, output in (("Anlage_Wf5", 3), ("Anlage_Wf9", 2)):
                    (assigned,) = [
                        row
                        for row in native["relationships"][slot]
                        if row["parameter"] == slot + "_Relais1_Nr"
                    ]
                    assert assigned["kind"] == "relay_assignment", assigned
                    assert assigned["number"] == output, assigned
                    assert assigned["source_slot"] == f"controller/R{output}", assigned
                    assert assigned["resolution"] == "native_reference_only", assigned
                # Native diagnostics identify the exact port without leaking
                # registry targets. Only the permission-filtered app links it.
                if dashboard.enabled(entry) and entry.options.get("show_engineering"):
                    user = await hass.auth.async_create_user(
                        "Native relationship qualification", group_ids=[GROUP_ID_ADMIN]
                    )
                    traffic = (
                        Peer.grants,
                        Peer.sessions,
                        Peer.lookups,
                        Peer.reads,
                        Peer.writes,
                        Peer.saves,
                        Peer.bulk_saves,
                    )
                    view = next(
                        item
                        for item in dashboard.dashboard_objects(hass, user)
                        if item["id"] == entry.entry_id
                    )
                    matches = [
                        obj
                        for obj in view["objects"]
                        if obj.get("native_slot") == "Solar_Kol1"
                    ]
                    assert len(matches) == 1, matches
                    relation = primary(matches[0]["relations"])
                    for key in (
                        "number",
                        "reference_quality",
                        "source_slot",
                        "source_port",
                    ):
                        assert relation[key] == reference[key], relation
                    sensor = registry.async_get_entity_id(
                        "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
                    )
                    assert sensor, "Missing native controller temperature"
                    assert relation["resolution"] == "linked", relation
                    assert relation["source_entity"] == sensor, relation
                    assert (
                        relation["source_object"]
                        == registry.async_get(sensor).device_id
                    )
                    # The parallel function reads the actual existing R1
                    # through the same canonical output relation.
                    (parallel_asset,) = [
                        obj
                        for obj in view["objects"]
                        if obj.get("native_slot") == "Anlage_Wf9"
                    ]
                    (parallel_relation,) = [
                        row
                        for row in parallel_asset["relations"]
                        if row["parameter"] == "Anlage_Wf9_Bezugsrelais1_Nr"
                    ]
                    assert parallel_relation["resolution"] == "linked", (
                        parallel_relation
                    )
                    assert parallel_relation["source_slot"] == "controller/R1"
                    assert parallel_relation["source_output_number"] == 1
                    assert (
                        parallel_relation["source_object"]
                        == registry.async_get(sensor).device_id
                    )
                    for slot, output in (("Anlage_Wf5", 3), ("Anlage_Wf9", 2)):
                        (asset,) = [
                            obj
                            for obj in view["objects"]
                            if obj.get("native_slot") == slot
                        ]
                        (assigned,) = [
                            row
                            for row in asset["relations"]
                            if row["parameter"] == slot + "_Relais1_Nr"
                        ]
                        assert assigned["kind"] == "relay_assignment", assigned
                        assert (
                            assigned["function_role"] == "function_assigned_output"
                        ), assigned
                        assert assigned["resolution"] == "linked", assigned
                        assert assigned["source_slot"] == f"controller/R{output}"
                        assert assigned["source_output_number"] == output, assigned
                        assert (
                            assigned["source_object"]
                            == registry.async_get(sensor).device_id
                        ), assigned
                    # Real HA read-only authorization must not expose raw
                    # native evidence or turn a relation into a control.
                    reader = await hass.auth.async_create_user(
                        "Native relationship reader", group_ids=[GROUP_ID_READ_ONLY]
                    )
                    try:
                        reader_view = next(
                            item
                            for item in dashboard.dashboard_objects(hass, reader)
                            if item["id"] == entry.entry_id
                        )
                        assert not reader_view["engineering"]
                        admin_objects = {obj["id"]: obj for obj in view["objects"]}
                        reader_objects = {
                            obj["id"]: obj for obj in reader_view["objects"]
                        }
                        for asset in reader_objects.values():
                            assert all(
                                not row.get("control") for row in asset["capabilities"]
                            )
                            for row in asset.get("relations", ()):
                                assert "parameter" not in row
                                assert "reference_quality" not in row
                                if row.get("source_entity"):
                                    assert reader.permissions.check_entity(
                                        row["source_entity"], POLICY_READ
                                    )
                                if row["resolution"] == "linked":
                                    targets = set(row.get("source_objects", ()))
                                    if row.get("source_object"):
                                        targets.add(row["source_object"])
                                    assert targets and targets <= reader_objects.keys()
                                    assert any(
                                        candidate["kind"] == row["kind"]
                                        and candidate["number"] == row["number"]
                                        and candidate["source_object"]
                                        == row["source_object"]
                                        and set(row.get("source_objects", ()))
                                        <= set(candidate.get("source_objects", ()))
                                        for candidate in admin_objects[asset["id"]][
                                            "relations"
                                        ]
                                    ), row
                    finally:
                        await hass.auth.async_remove_user(reader)
                    assert (
                        Peer.grants,
                        Peer.sessions,
                        Peer.lookups,
                        Peer.reads,
                        Peer.writes,
                        Peer.saves,
                        Peer.bulk_saves,
                    ) == traffic
                    # Supply independent real packet fields to the existing HA
                    # HTTP peer; do not inject relationship or dashboard state.
                    with (
                        patch.dict(Peer.relationship_temperatures, {2: 51.5}),
                        patch.dict(
                            Peer.module_temperature_packets, {"7E61": (62.5, "°C")}
                        ),
                    ):
                        await entry.runtime_data.coordinator.async_refresh()
                        await hass.async_block_till_done()
                        view = next(
                            item
                            for item in dashboard.dashboard_objects(hass, user)
                            if item["id"] == entry.entry_id
                        )
                        browser_readings = {}
                        for slot, numbers in (
                            ("Anlage_Wf2", (1, 2)),
                            ("Anlage_Wf5", (22, 2, 1, 22)),
                            ("Wmz1", (1, 2)),
                        ):
                            (asset,) = [
                                obj
                                for obj in view["objects"]
                                if obj.get("native_slot") == slot
                            ]
                            for number, reference_number in enumerate(numbers, 1):
                                name = f"{slot}_Sensor{number}_Nr"
                                (relation,) = [
                                    row
                                    for row in asset["relations"]
                                    if row["parameter"] == name
                                ]
                                if reference_number == 22:
                                    uid = "00_0010_7E61_0100__000_2_0"
                                    expected = 62.5
                                else:
                                    field = 2 * (reference_number - 1)
                                    uid = f"00_0010_7112_0100__{field:03d}_2_0"
                                    expected = (
                                        Peer.temperature[0]
                                        if reference_number == 1
                                        else Peer.relationship_temperatures[
                                            reference_number
                                        ]
                                    )
                                source = registry.async_get_entity_id(
                                    "sensor", "deltasol", f"isolated-gateway_{uid}"
                                )
                                assert source, (slot, name)
                                assert relation["resolution"] == "linked", relation
                                assert relation["source_entity"] == source, relation
                                assert float(hass.states.get(source).state) == expected
                                assert (
                                    hass.states.get(source).attributes[
                                        "unit_of_measurement"
                                    ]
                                    == "°C"
                                )
                                assert relation.get("function_role"), relation
                                if slot in ("Anlage_Wf2", "Anlage_Wf5"):
                                    if slot == "Anlage_Wf2":
                                        role = (
                                            "function_heat_source",
                                            "function_heat_sink",
                                        )[number - 1]
                                        group = "function_differential"
                                    else:
                                        role, group = (
                                            (
                                                "function_thermostat_sensor",
                                                "function_thermostat_a",
                                            ),
                                            (
                                                "function_thermostat_sensor",
                                                "function_thermostat_b",
                                            ),
                                            (
                                                "function_differential_source",
                                                "function_differential",
                                            ),
                                            (
                                                "function_differential_sink",
                                                "function_differential",
                                            ),
                                        )[number - 1]
                                    assert relation["function_role"] == role, relation
                                    assert relation["function_group"] == group, relation
                                    browser_readings.setdefault(slot, []).append(
                                        [
                                            source,
                                            role,
                                            expected,
                                            "°C",
                                            "Owner shared temperature"
                                            if reference_number == 22
                                            else None,
                                            group,
                                        ]
                                    )
                        shared = registry.async_get_entity_id(
                            "sensor",
                            "deltasol",
                            "isolated-gateway_00_0010_7E61_0100__000_2_0",
                        )
                        original_name = registry.async_get(shared).name
                        try:
                            registry.async_update_entity(
                                shared, name="Owner shared temperature"
                            )
                            await hass.async_block_till_done()
                            await qualify_native_browser(
                                hass,
                                user,
                                entry.entry_id,
                                function_readings=browser_readings,
                            )
                        finally:
                            registry.async_update_entity(shared, name=original_name)
                            await hass.auth.async_remove_user(user)
                            await hass.async_block_till_done()
                        print(
                            "NATIVE_CONTRACT warm function role browser PASS",
                            flush=True,
                        )
                    await entry.runtime_data.coordinator.async_refresh()
                    await hass.async_block_till_done()
                    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == traffic[-3:]
                print(
                    "NATIVE_CONTRACT RES-02/03 native relationship parity PASS",
                    flush=True,
                )
            # The relationship journey adds and removes real HTTP routes
            # while the ordinary scheduler runs. A source change can leave
            # a legitimate deferred inventory turn after the earlier drain.
            # Settle that existing work, not a second forced full scan,
            # before measuring a NEW production-paced periodic rotation.
            if inventory_refresh_pending(relay, include_controls=True):
                boundary = (relay.data.controller, relay.data.changeset)
                controls = (
                    relay.data.configuration.keys() | relay.data.capabilities.keys()
                )
                mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
                await refresh_external_inventory(relay, continue_inventory=True)
                assert relay.last_update_success
                assert (relay.data.controller, relay.data.changeset) == boundary
                assert controls <= (
                    relay.data.configuration.keys() | relay.data.capabilities.keys()
                )
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
            # Begin from the genuine converged snapshot, not an edited cursor.
            assert not inventory_refresh_pending(relay, include_controls=True)
            assert relay.data.inventory_cursor is None
            assert relay.data.inventory_pending is None
            assert not relay.data.hardware_pending
            known_controls = set(relay.data.configuration)
            identity = relay.data.controller
            changeset = relay.data.changeset
            make_relay_observations_due(relay)
            mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
            started = time.monotonic()
            # Observe the real peer for the whole scenario. Background work
            # may complete on either side of an explicit HA refresh.
            trace = []
            before = Peer.sessions
            requested = set()
            catalog = relay._configuration_catalog()
            contracts = relay.data.profile.settings_for(changeset, catalog)
            groups = {group.address: group for group in relay.data.profile.groups}

            def inventory_observations(snapshot):
                rows = {
                    ("selector", name): (row.index, stamp)
                    for name, row in snapshot.selector_hints.items()
                    if (stamp := snapshot.selector_observation_times.get(name))
                    is not None
                }
                for kind, roles in (
                    ("input", snapshot.input_roles),
                    ("output", snapshot.output_roles),
                ):
                    rows.update(
                        ((kind, name), (row.index, stamp))
                        for name, (row, stamp) in roles.items()
                        if stamp is not None
                    )
                for slot, flags in snapshot.module_flags.items():
                    stamp = snapshot.module_flag_times.get(slot)
                    if stamp is not None:
                        rows.update(
                            (("module", name), (row.index, stamp))
                            for name, row in flags.items()
                        )
                return rows

            initial_rows = inventory_observations(relay.data)

            def evidence():
                # Only completed grants contribute. The wire trace is the
                # independent source; scheduler bookkeeping is not proof.
                completed = [row for row in trace if row["end"] is not None]
                reads = {index for row in completed for _, index in row["read_indices"]}
                lookups = {
                    value for row in completed for _, value in row["lookup_hashes"]
                }
                responses = [set(row["read_responses"]) for row in completed]
                current = relay.data
                live_names = {
                    cap.setting.name for cap in current.configuration.values()
                }
                settled = set()
                for setting in contracts:
                    name = setting.name
                    if name not in requested:
                        continue
                    if setting.index in reads or semantic_hash(name) in lookups:
                        settled.add(name)
                    if (
                        setting.owner_relay is None
                        or current.property_reasons.get(name) != "inactive"
                    ):
                        continue
                    group = groups[setting.owner_address]
                    mode = group.indices[setting.owner_relay - 1]
                    if any(
                        (mode - 4, 0, False) in reply
                        and any((mode, value, False) in reply for value in (0, 2, 4))
                        for reply in responses
                    ):
                        assert name not in live_names
                        settled.add(name)
                renewed = {
                    (kind, name)
                    for (kind, name), (index, stamp) in inventory_observations(
                        current
                    ).items()
                    if (
                        (kind, name) not in initial_rows
                        or stamp > initial_rows[kind, name][1]
                    )
                    and (
                        index in reads
                        or (kind != "output" and semantic_hash(name) in lookups)
                    )
                }
                return renewed, settled

            async def refresh_rotation():
                await relay.async_refresh()
                assert relay.last_update_success, relay.last_exception
                assert relay.data.controller == identity
                assert relay.data.changeset == changeset
                assert known_controls <= relay.data.configuration.keys()
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
                if relay.data.inventory_pending is not None:
                    requested.update(relay.data.inventory_pending[0])

            assert Peer.cadence_trace is None
            Peer.cadence_trace = trace
            try:
                with (
                    patch.object(relay, "_last_full_attempt", overdue_inventory(relay)),
                    patch(
                        "custom_components.deltasol.parameters.SESSION_GAP_SECONDS",
                        1.5,
                    ),
                    patch.object(
                        deltasol, "DISCOVERY_BATCH_GAP_SECONDS", normal_read_gap
                    ),
                ):
                    async with asyncio.timeout(30):
                        while True:
                            await refresh_rotation()
                            renewed, settled = evidence()
                            if renewed or settled:
                                break
                            await asyncio.sleep(0.1)
                    # Prove observed deferred work eventually reaches the
                    # wire, even if a concurrent refresh clears its flag.
                    async with asyncio.timeout(90):
                        while requested - settled:
                            await refresh_rotation()
                            renewed, settled = evidence()
                            if requested - settled:
                                await asyncio.sleep(0.1)
                await hass.async_block_till_done()
            finally:
                Peer.cadence_trace = None
                renewed, settled = evidence()
                print(
                    "DEVELOPER_ROTATION_EVIDENCE "
                    + json.dumps(
                        {
                            "renewed": sorted(renewed),
                            "attempted": sorted(settled),
                            "unproven": sorted(requested - settled),
                            "pending": sorted(relay.data.inventory_pending[0])
                            if relay.data.inventory_pending
                            else [],
                            "cursor": relay.data.inventory_cursor,
                            "reasons": {
                                name: relay.data.property_reasons.get(name)
                                for name in sorted(requested - settled)
                            },
                            "operating_target_seconds": relay._operational_refresh_interval().total_seconds(),
                            "operating_samples": relay._operating_timing_cycles,
                            "operating_remaining": len(relay._operating_timing_pending),
                            "priority_pending": relay.has_priority_control_work(),
                            "grants": len(trace),
                        }
                    ),
                    flush=True,
                )
            assert not requested - settled, requested - settled
            rotation_grants = Peer.sessions - before
            assert 0 < rotation_grants < full_sessions
            assert relay.data.controller == identity
            assert relay.data.changeset == changeset
            assert known_controls <= relay.data.configuration.keys()
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
            print(
                f"DEVELOPER_PERFORMANCE periodic rotation grants={rotation_grants} "
                f"controls={len(relay.data.configuration)} "
                f"elapsed={time.monotonic() - started:.2f}s "
                "(production cooldown, loopback peer)",
                flush=True,
            )

    # Monitoring and HQM restoration continue from this genuine completed
    # archive on the next bounded native process; no recapture or replay.


async def native_configuration_change_lifecycle(hass, entry, registry, request=None):
    """Actual native saves, durable original, reviewed undo/restore and acceptance."""
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.deltasol.configuration import configuration_change_view

    uid = "isolated-gateway_7112_SDKarte_Logging_Intervall_configuration"
    entity_id = registry.async_get_entity_id("number", "deltasol", uid)
    assert entity_id

    async def ready_configuration_owner():
        # A registered entity is not necessarily ready after startup/reload.
        # Observe autonomous revalidation on the current owner, never force it.
        current = None
        try:
            async with asyncio.timeout(45):
                while True:
                    runtime = getattr(entry, "runtime_data", None)
                    current = vbus_owner(runtime) if runtime else None
                    state = hass.states.get(entity_id)
                    if (
                        entry.state == ConfigEntryState.LOADED
                        and runtime is not None
                        and not runtime.closing
                        and current is not None
                        and not current.closing
                        and current.last_update_success
                        and current.data is not None
                        and uid in current.data.configuration
                        and state is not None
                        and state.state not in ("unknown", "unavailable")
                    ):
                        return runtime
                    await asyncio.sleep(0.1)
        except TimeoutError as error:
            reason = getattr(current, "last_exception", None)
            raise AssertionError(
                f"Configuration did not recover: {entry.state}, {reason}"
            ) from error

    relay = vbus_owner(await ready_configuration_owner())
    cap = relay.data.configuration[uid]
    original = cap.value
    assert uid not in entry.runtime_data.configuration_changes
    before = Peer.saves

    async def set_value(value):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id, "value": value},
            blocking=True,
        )

    def view():
        return configuration_change_view(
            entry.runtime_data.configuration_changes.get(uid),
            vbus_owner(entry.runtime_data).data.configuration[uid],
        )

    async def change(action, token, *, rejected=False):
        if request is not None:
            result = await request(entity_id, action, token)
            assert result["success"] is not rejected, result
            return
        try:
            await vbus_owner(entry.runtime_data).async_set_configuration(
                uid, None, change_action=action, change_token=token
            )
        except HomeAssistantError:
            assert rejected
        else:
            assert not rejected

    await set_value(original + 1)
    first = view()
    assert first["original"] == original and first["current"] == original + 1
    await set_value(original + 2)
    second = view()
    assert second["original"] == original and second["previous"] == original + 1
    assert second["current"] == original + 2 and second["restore"] and second["undo"]
    await set_value(original + 2)
    assert Peer.saves == before + 2 and view() == second
    await change("restore", first["token"], rejected=True)
    assert Peer.saves == before + 2
    stored = await entry.runtime_data.capture_store.async_load()
    assert stored["configuration_changes"][uid]["original"]["raw"] == cap.raw

    # Combine the actual journal persistence reload with native dashboard
    # authorization/Undo in the same packaged scenario.
    sensor = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
    )
    assert sensor
    await native_reload_while_startup_waits(
        hass,
        entry,
        sensor,
        lambda: hass.config_entries.async_reload(entry.entry_id),
    )
    assert vbus_owner(entry.runtime_data) is not relay
    runtime = await ready_configuration_owner()
    persisted = stored["configuration_changes"][uid]
    assert runtime.configuration_changes[uid] == persisted
    assert registry.async_get_entity_id("number", "deltasol", uid) == entity_id
    assert view()["original"] == original
    assert view()["current"] == original + 2
    assert Peer.saves == before + 2

    # An external edit between display and command must be detected on
    # the live grant, not just against the cached token. No mutation.
    reviewed = view()
    Peer.settings[18234] += 1
    await change("restore", reviewed["token"], rejected=True)
    assert Peer.saves == before + 2
    assert vbus_owner(entry.runtime_data).last_update_success
    external = view()
    assert external["status"] == "change_external"
    assert external["current"] == original + 3
    assert external["original"] == original
    assert external["previous"] == original + 1
    assert external["token"] != reviewed["token"]
    await change("undo", external["token"])
    assert view()["current"] == original + 1 and Peer.saves == before + 3
    await change("restore", view()["token"])
    assert uid not in entry.runtime_data.configuration_changes
    assert float(hass.states.get(entity_id).state) == original
    assert Peer.saves == before + 4
    await set_value(original + 1)
    await change("accept", view()["token"])
    assert uid not in entry.runtime_data.configuration_changes
    assert Peer.saves == before + 5
    await set_value(original)
    await change("accept", view()["token"])
    assert Peer.saves == before + 6
    assert uid not in entry.runtime_data.configuration_changes
    print("NATIVE_CONTRACT configuration undo/restore/accept PASS", flush=True)


async def await_native_measurement_outcome(relay, label, predicate, evidence):
    """Prove bounded native outcomes independently of coordinator turn count."""
    started = time.monotonic()
    try:
        async with asyncio.timeout(30):
            while not predicate():
                await relay.async_refresh()
                assert relay.last_update_success, relay.last_exception
                if not predicate():
                    await asyncio.sleep(0.1)
    except TimeoutError as error:
        snapshot = relay.data
        raise AssertionError(
            "Native measurement did not converge",
            {
                "scenario": label,
                "elapsed_seconds": time.monotonic() - started,
                "evidence": evidence(),
                "priority_work": relay.has_priority_control_work(),
                "pending_names": sorted(relay._pending_names),
                "pending_relays": sorted(relay._pending_relay_recovery),
                "selectors": snapshot.selector_coverage if snapshot else None,
                "transport": relay.api.parameter_transport_health(),
            },
        ) from error
    print(
        f"NATIVE_MEASUREMENT {label} elapsed={time.monotonic() - started:.3f}s "
        f"evidence={evidence()}",
        flush=True,
    )


def parameter_read_job_contains(operation, reader, args, name):
    """Recognize the same bound reader in plain and mixed-grant executor jobs."""
    # The worker now receives native physical authority plus an exact callable.
    if (
        getattr(operation, "__name__", None) == "execute_parameter_grant"
        and getattr(operation, "__self__", None) is getattr(reader, "__self__", None)
        and len(args) >= 2
    ):
        operation, args = args[1], args[2:]
    while isinstance(operation, partial):
        args = (*operation.args, *args)
        operation = operation.func
    return operation == reader and len(args) > 2 and name in args[2]


async def native_hqm_fallback(hass, entry, registry):
    """Use one native HQM entity through HTTP, guarded VBus and HTTP recovery."""
    runtime = entry.runtime_data
    telemetry = runtime.coordinator
    relay = vbus_owner(runtime)
    power = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{HQM_SENSOR_UID}"
    )
    assert power
    original = registry.async_get(power)
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    fields = {
        "000_4_0": ("Energy total", "Wh", 456),
        "008_4_0": ("Energy today", "Wh", 12),
        "012_4_0": ("Energy week", "Wh", 34),
        "016_4_0": ("Volume", "l", 567),
    }
    names = {
        "Wmz1_Wert_Wh": 17279,
        "Wmz1_Wert_GWh": 17280,
        "Wmz1_WertHeute_Wh": 17283,
        "Wmz1_WertHeute_GWh": 17284,
        "Wmz1_WertWoche_Wh": 17291,
        "Wmz1_WertWoche_GWh": 17292,
        "Wmz1_Volumen_L": 17315,
        "Wmz1_Leistung_W": 17346,
    }
    values = {
        17279: 123,
        17280: 2,
        17283: 45,
        17284: 0,
        17291: 67,
        17292: 0,
        17315: 789,
        17346: 2345,
    }

    async def await_hqm_evidence(label, predicate):
        def evidence():
            return {
                "power": str(hass.states.get(power)),
                "lookups": Peer.hqm_power_lookups,
                "reads": Peer.hqm_reads,
                "fallbacks": sorted(telemetry.fallback_keys),
                "retry": repr(relay._measurement_retries.get(HQM_SENSOR_UID)),
            }

        await await_native_measurement_outcome(relay, label, predicate, evidence)

    def observed(entity, value, mapping):
        state = hass.states.get(entity)
        return (
            state is not None
            and state.state not in ("unknown", "unavailable")
            and float(state.state) == value
            and state.attributes.get("source") == "vbus"
            and state.attributes.get("freshness") == "unknown"
            and state.attributes.get("source_mapping", "").endswith(mapping)
        )

    with (
        patch.dict(Peer.extra_lookups, {semantic_hash(n): i for n, i in names.items()}),
        patch.dict(Peer.extra_values, values),
        patch.dict(Peer.hqm_fields, fields, clear=True),
    ):
        try:
            await telemetry.async_refresh()
            await hass.async_block_till_done()
            entities = {
                field: registry.async_get_entity_id(
                    "sensor", "deltasol", f"isolated-gateway_00_0010_7131_0100__{field}"
                )
                for field in fields
            }
            assert all(entities.values())
            assert all(
                registry.async_get(entity).device_id == original.device_id
                for entity in entities.values()
            )
            before = Peer.hqm_reads
            await relay.async_refresh()
            assert Peer.hqm_reads == before
            # Keep one observed field as positive physical meter evidence.
            power_hash = semantic_hash("Wmz1_Leistung_W")
            async with relay._lock:
                last_power = hass.states.get(power).state
                before_lookup = Peer.hqm_power_lookups
                # Install the unresolved response BEFORE exposing missing
                # HTTP data; an automatic fallback may run during that poll.
                Peer.extra_lookups.pop(power_hash)
                Peer.hqm_fields.clear()
                Peer.hqm_fields["016_4_0"] = fields["016_4_0"]
                Peer.hqm_power_missing = True
            await telemetry.async_refresh()
            await await_hqm_evidence(
                "unresolved power lookup",
                lambda: (
                    Peer.hqm_power_lookups > before_lookup
                    and hass.states.get(power).state == last_power
                    and hass.states.get(power).attributes["freshness"]
                    == "stale_last_known"
                    and HQM_SENSOR_UID in relay._measurement_retries
                ),
            )
            assert hass.states.get(power).state == last_power
            assert hass.states.get(power).attributes["freshness"] == "stale_last_known"
            assert HQM_SENSOR_UID in relay._measurement_retries
            lookup_count = Peer.hqm_power_lookups
            async with relay._lock:
                Peer.extra_lookups[power_hash] = names["Wmz1_Leistung_W"]
            await relay.async_refresh()
            assert Peer.hqm_power_lookups == lookup_count
            assert hass.states.get(power).state == last_power
            assert hass.states.get(power).attributes["freshness"] == "stale_last_known"
            # Advance only the retry deadline, without changing production
            # timeouts or the operational cadence in this native test.
            async with relay._lock:
                retry = relay._measurement_retries[HQM_SENSOR_UID]
                relay._measurement_retries[HQM_SENSOR_UID] = (*retry[:-1], 0)
            await await_hqm_evidence(
                "power retry and verified readback",
                lambda: (
                    Peer.hqm_power_lookups > lookup_count
                    and observed(power, 2345, "/17346")
                    and all(
                        observed(entities[field], expected, mapping)
                        for field, expected, mapping in (
                            ("000_4_0", 2000000123, "/17280"),
                            ("008_4_0", 45, "/17284"),
                            ("012_4_0", 67, "/17292"),
                        )
                    )
                ),
            )
            # Swap the presence anchor and prove the volume alternative too.
            Peer.hqm_fields.clear()
            Peer.hqm_fields["000_4_0"] = fields["000_4_0"]
            await telemetry.async_refresh()
            await await_hqm_evidence(
                "volume alternative",
                lambda: observed(entities["016_4_0"], 789, "/17315"),
            )
            # CONFIG_SELECTORS live in extra_values, which the wire peer
            # reads before settings. Observe a real guarded inactive Type
            # before checking that every missing fallback was withdrawn.
            # Keep healthy HTTP separate from the missing-field cohort.
            affected = [
                power,
                *(entities[field] for field in fields if field not in Peer.hqm_fields),
            ]
            trace = []

            def inactive_observed():
                return any(
                    row["end"] is not None
                    and (17260, 0, False) in row["read_responses"]
                    for row in trace
                )

            def fallback_withdrawn():
                return all(
                    hass.states.get(entity).attributes["freshness"]
                    == "stale_last_known"
                    for entity in affected
                )

            async with relay._lock:
                selected_type = Peer.extra_values[17260]
                assert selected_type in (1, 2)
                retained = {entity: hass.states.get(entity) for entity in affected}
                for entity, state in retained.items():
                    assert state.attributes["source"] == "vbus", (entity, state)
                    assert state.attributes["freshness"] == "unknown", (entity, state)
                assert Peer.cadence_trace is None
                Peer.cadence_trace = trace
                Peer.extra_values[17260] = 0
            try:
                await await_hqm_evidence(
                    "inactive meter fallback withdrawal",
                    lambda: inactive_observed() and fallback_withdrawn(),
                )
                # Exact grant packing and response counts are diagnostics.
                # The last valid values and timestamps must survive unchanged.
                print(
                    "NATIVE_MEASUREMENT inactive HQM "
                    f"grants={len(trace)} "
                    f"responses={sum(len(row['read_responses']) for row in trace)}",
                    flush=True,
                )
                async with relay._lock:
                    for entity, prior in retained.items():
                        state = hass.states.get(entity)
                        assert (
                            state.state == prior.state
                            and state.attributes["freshness"] == "stale_last_known"
                            and state.attributes["source"] == "vbus"
                            and state.attributes["observed_at"]
                            == prior.attributes["observed_at"]
                        ), (entity, str(state), dict(state.attributes), trace)
                    state = hass.states.get(entities["000_4_0"])
                    assert float(state.state) == 456
                    assert state.attributes["source"] == "http"
            finally:
                async with relay._lock:
                    Peer.cadence_trace = None
                    Peer.extra_values[17260] = selected_type
            Peer.hqm_power_missing = False
            Peer.hqm_fields.update(fields)
            await telemetry.async_refresh()
            assert float(hass.states.get(power).state) == 1000
            assert hass.states.get(power).attributes["source"] == "http"
            before = Peer.hqm_reads
            await relay.async_refresh()
            assert Peer.hqm_reads == before
            assert registry.async_get(power).id == original.id
            assert registry.async_get(power).device_id == original.device_id
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
            print("NATIVE_CONTRACT DS-REL/PAR HQM source fallback PASS", flush=True)
        finally:
            Peer.hqm_power_missing = False
            Peer.hqm_fields.clear()
            await telemetry.async_refresh()


async def native_actual_output_fallback(hass, entry, registry):
    """Actual controller and EM1 output entities through native HTTP/TCP reads."""
    runtime = entry.runtime_data
    telemetry = runtime.coordinator
    relay = vbus_owner(runtime)
    fields = {
        "7112": {f"{39 + n:03d}_1_0": 100 if n == 4 else 20 + n for n in range(1, 6)},
        "7E61": {f"{11 + n:03d}_1_0": 30 + n for n in range(1, 6)},
    }
    fields["7112"].update({"064_1_0": 65, "065_1_0": 66})
    # The independent peer responds to numeric native registers, never
    # semantic lookup for these volatile zero-hash values.
    indices = {
        f"{address}/{offset + n:03d}_1_0": base + 14 * (n - 1)
        for address, offset, base in (("7112", 39, 1972), ("7E61", 11, 2168))
        for n in range(1, 6)
    }
    indices.update({"7112/064_1_0": 2603, "7112/065_1_0": 2618})
    values = {index: 40 + i for i, index in enumerate(indices.values())}
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    assert Peer.em_present
    entities = {}
    identity = {}
    with (
        patch.dict(Peer.output_fields, fields, clear=True),
        patch.dict(Peer.extra_values, values),
        patch.dict(Peer.module_temperature_packets, {"7E61": (30, "°C")}),
    ):
        try:
            await telemetry.async_refresh()
            await hass.async_block_till_done()
            for route in indices:
                address, field = route.split("/")
                uid = f"isolated-gateway_00_0010_{address}_0100__{field}"
                entity = registry.async_get_entity_id("sensor", "deltasol", uid)
                assert entity, (route, uid)
                entities[route] = entity
                row = registry.async_get(entity)
                identity[route] = (row.id, row.device_id)
                state = hass.states.get(entity)
                assert state and float(state.state) == fields[address][field], (
                    route,
                    state,
                )

            def observed(route):
                state = hass.states.get(entities[route])
                return (
                    state is not None
                    and state.state not in ("unknown", "unavailable")
                    and float(state.state) == values[indices[route]]
                    and state.attributes.get("source") == "vbus"
                    and state.attributes.get("source_mapping", "").endswith(
                        f"/{indices[route]}"
                    )
                )

            def evidence():
                return {
                    route: str(hass.states.get(entity))
                    for route, entity in entities.items()
                }

            Peer.output_missing.update(indices)
            await telemetry.async_refresh()
            await await_native_measurement_outcome(
                relay,
                "actual physical output readback",
                lambda: all(map(observed, indices)),
                evidence,
            )
            # Recovery uses the same registered sensor, not a second output
            # entity; the live packet always takes precedence.
            Peer.output_missing.clear()
            await telemetry.async_refresh()
            for route, entity in entities.items():
                address, field = route.split("/")
                state = hass.states.get(entity)
                row = registry.async_get(entity)
                assert (row.id, row.device_id) == identity[route]
                assert float(state.state) == fields[address][field], (route, state)
                assert state.attributes["source"] == "http", (route, state)
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
            print(
                "NATIVE_CONTRACT physical output readback (12 ports) PASS", flush=True
            )
        finally:
            Peer.output_missing.clear()
            Peer.output_fields.clear()
            await telemetry.async_refresh()


async def native_heating_packet_fallback(hass, entry, registry):
    """Native sensor identity through independent circuit packet and register reads."""
    runtime = entry.runtime_data
    telemetry = runtime.coordinator
    relay = vbus_owner(runtime)
    fields = {
        "000_2_0": ("Flow set temperature", "°C", 41.0),
        "002_1_0": ("Operating state", "", 7),
    }
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    entities = {}
    registered = {}
    with (
        patch.dict(Peer.heating_packet_fields, fields, clear=True),
        patch.dict(Peer.extra_values, {13684: 1, 13685: 1, 13687: 8, 13812: 425}),
    ):
        try:
            assert Peer.settings[60] == 0
            await telemetry.async_refresh()
            await hass.async_block_till_done()
            for field, (_, _, value) in fields.items():
                uid = f"isolated-gateway_00_0010_7121_0100__{field}"
                entity = registry.async_get_entity_id("sensor", "deltasol", uid)
                assert entity
                entities[field] = entity
                row = registry.async_get(entity)
                registered[field] = (row.id, row.device_id)
                assert float(hass.states.get(entity).state) == value
            # Keep each sibling independently live; remove the exact target
            # first, then the native operating reason. No extra HA entities.
            for field, index, expected in (
                ("000_2_0", 13812, 42.5),
                ("002_1_0", 13687, 8),
            ):
                Peer.heating_packet_fields.pop(field)
                await telemetry.async_refresh()

                def observed(field=field, expected=expected, index=index):
                    state = hass.states.get(entities[field])
                    return (
                        state is not None
                        and state.state not in ("unknown", "unavailable")
                        and float(state.state) == expected
                        and state.attributes.get("source") == "vbus"
                        and state.attributes.get("source_mapping", "").endswith(
                            f"/{index}"
                        )
                    )

                await await_native_measurement_outcome(
                    relay,
                    f"heating circuit {field} fallback",
                    observed,
                    lambda: {f: str(hass.states.get(e)) for f, e in entities.items()},
                )
                Peer.heating_packet_fields[field] = fields[field]
                await telemetry.async_refresh()
                state = hass.states.get(entities[field])
                assert float(state.state) == fields[field][2], state
                assert state.attributes["source"] == "http", state
                row = registry.async_get(entities[field])
                assert (row.id, row.device_id) == registered[field]
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
            print(
                "NATIVE_CONTRACT heating target and Betriebsstatus readback PASS",
                flush=True,
            )
        finally:
            Peer.heating_packet_fields.clear()
            await telemetry.async_refresh()


async def native_passive_bootstrap(hass, entry, registry, directory):
    """Actual native HA source publication, loss and recovery on two sockets."""
    from homeassistant.config_entries import ConfigEntryState

    uid = f"isolated-gateway_{SENSOR_UID}"
    sensor = registry.async_get_entity_id("sensor", "deltasol", uid)
    original = registry.async_get(sensor)
    assert original
    previous = vbus_owner(entry.runtime_data).data
    expected = previous.capabilities.keys() | previous.configuration.keys()
    options = dict(entry.options)
    previous_temperature = Peer.temperature
    previous_keep = Peer.keep_connected
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    path = directory / "deltasol" / "vbus_specification.vsf"
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile("/reference/vbus_specification.vsf", path)

    async def await_source(
        source, value, timeout, *, closed_after=None, connected_after=None
    ):
        # Native source selection and peer socket transitions are independent
        # observations. Require both within the original scenario deadline.
        try:
            async with asyncio.timeout(timeout):
                while True:
                    state = hass.states.get(sensor)
                    if (
                        state
                        and state.attributes.get("source") == source
                        and state.state not in ("unknown", "unavailable")
                        and float(state.state) == value
                        and (
                            closed_after is None
                            or Peer.passive_loss_closures > closed_after
                        )
                        and (
                            connected_after is None
                            or Peer.passive_connections > connected_after
                        )
                    ):
                        return state
                    await asyncio.sleep(0.1)
        except TimeoutError as error:
            diagnostic = registry.async_get_entity_id(
                "sensor", "deltasol", f"{entry.entry_id}_vbus_communication"
            )
            evidence = hass.states.get(diagnostic) if diagnostic else None
            raise AssertionError(
                "Native passive source transition timed out",
                {
                    "expected": (source, value),
                    "actual": str(hass.states.get(sensor)),
                    "passive": evidence.attributes.get("passive_observation")
                    if evidence
                    else None,
                    "peer_connections": Peer.passive_connections,
                    "peer_loss_closures": Peer.passive_loss_closures,
                    "closed_after": closed_after,
                    "connected_after": connected_after,
                    "peer_http_polls": Peer.stream_http_polls,
                    "peer_passive_commands": Peer.passive_command_attempts,
                },
            ) from error

    # Stop the old gateway owner before the independent peer changes its
    # advertised revision. The same HA entry and registry must survive.
    assert await hass.config_entries.async_unload(entry.entry_id)
    try:
        Peer.streaming_test = True
        Peer.keep_connected = True
        Peer.temperature = (42.0, "°C")
        Peer.stream_temperature_raw = 471
        Peer.stream_http_polls = 0
        Peer.passive_connections = 0
        Peer.passive_loss_closures = 0
        Peer.passive_command_attempts = 0
        hass.config_entries.async_update_entry(
            entry,
            options={
                **options,
                "scan_interval": 10,
                "periodic_vbus_performance_test": False,
            },
        )
        started = time.monotonic()
        assert await hass.config_entries.async_setup(entry.entry_id)
        state = await await_source("vbus_passive", 47.1, 10)
        assert state.attributes["captured_at"] is None
        assert state.attributes["freshness"] == "recent_wire_receipt"
        first_stamp = state.attributes["observed_at"]
        polls = Peer.stream_http_polls
        Peer.stream_temperature_raw = 483
        state = await await_source("vbus_passive", 48.3, 5)
        assert state.attributes["observed_at"] != first_stamp
        assert Peer.stream_http_polls == polls, "stream waited for HTTP"

        # Hold the existing HTTP executor call while the independent native
        # socket reports a new measured value. The state must update before
        # the pending GET completes, without another request or mutation.
        telemetry = entry.runtime_data.coordinator
        entered = threading.Event()
        release = threading.Event()
        fetch = telemetry.api.fetch_data

        def held_http():
            entered.set()
            assert release.wait(15), "test did not release pending HTTP"
            return fetch()

        with patch.object(telemetry.api, "fetch_data", side_effect=held_http):
            pending = asyncio.create_task(telemetry.async_refresh())
            try:
                async with asyncio.timeout(5):
                    while not entered.is_set():
                        await asyncio.sleep(0.01)
                Peer.stream_temperature_raw = 489
                state = await await_source("vbus_passive", 48.9, 5)
                assert not pending.done(), "stream waited for HTTP completion"
                assert Peer.stream_http_polls == polls
                assert state.attributes["freshness"] == "recent_wire_receipt"
                # Prove diagnostic authority at the same native publication.
                # A subsequent HTTP commit can legitimately select a newer
                # observation; it is not evidence that the stream waited.
                diagnostic = registry.async_get_entity_id(
                    "sensor", "deltasol", f"{entry.entry_id}_vbus_communication"
                )
                assert diagnostic
                observed = hass.states.get(diagnostic).attributes["passive_observation"]
                assert observed["catalogue_available"] and observed["live_authority"]
                assert not observed["command_authority"]
                assert any(
                    row["source_address"] == "0x7112"
                    and row["destination_address"] == "0x0010"
                    and row["protocol"] == "0x10"
                    for row in observed["topology"]
                )
            finally:
                release.set()
                await pending
        assert Peer.passive_connections == 1
        print(
            "NATIVE_CONTRACT RES-01 independent passive bootstrap "
            f"elapsed={time.monotonic() - started:.2f}s HTTP={polls}",
            flush=True,
        )
        # Snapshot the connection epoch before inducing a loss; the observer
        # may reconnect while HTTP fallback is already being published.
        connections = Peer.passive_connections
        closures = Peer.passive_loss_closures
        Peer.stream_temperature_raw = None
        await await_source("http", 42, 12, closed_after=closures)
        assert Peer.passive_loss_closures > closures
        Peer.stream_temperature_raw = 496
        # The existing HTTP owner automatically reconnects the observer;
        # no native action, extra poller or test-only refresh is necessary.
        await await_source("vbus_passive", 49.6, 25, connected_after=connections)
        assert Peer.passive_connections > connections
        assert Peer.passive_command_attempts == 0
        assert registry.async_get(sensor).id == original.id
        assert registry.async_get(sensor).device_id == original.device_id
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        print("NATIVE_CONTRACT RES-01 stream loss/recovery PASS", flush=True)
    finally:
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)
        Peer.streaming_test = False
        Peer.stream_temperature_raw = None
        Peer.keep_connected = previous_keep
        Peer.temperature = previous_temperature
        hass.config_entries.async_update_entry(entry, options=options)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await await_parameter_start(entry)
        await await_native_control_recovery(vbus_owner(entry.runtime_data), expected)
    assert registry.async_get_entity_id("sensor", "deltasol", uid) == sensor
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations


async def native_registry_cleanup_prepare(hass, entry, registry, controller_device):
    """Exercise exact command defaults and real admin review before native reload."""
    from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER

    from custom_components.deltasol import dashboard

    # This journey runs only against the current candidate, never the
    # published predecessor. A removed mandatory API must fail, not skip.
    assert callable(dashboard.ws_registry_cleanup)
    assert dashboard.enabled(entry) and entry.options.get("show_engineering")
    key = "00_6651_7112_0200__000_1_0"
    legacy = registry.async_get_or_create(
        "sensor",
        "deltasol",
        key,
        config_entry=entry,
        device_id=controller_device,
        suggested_object_id="legacy_module_command",
    )
    assert legacy.disabled_by is None
    Peer.observed_module_commands = True
    telemetry = entry.runtime_data.coordinator
    await telemetry.async_refresh()
    await hass.async_block_till_done()
    assert key in telemetry.data
    assert hass.states.get(legacy.entity_id) is not None
    fresh = registry.async_get_entity_id(
        "sensor", "deltasol", "isolated-gateway_00_6651_7112_0200__001_3_0"
    )
    # The current native admission contract must not create transport-only
    # registrations; previously retained identities still work.
    assert fresh is None
    admin = await hass.auth.async_create_user(
        "Registry cleanup administrator", group_ids=[GROUP_ID_ADMIN]
    )
    resident = await hass.auth.async_create_user(
        "Registry cleanup resident", group_ids=[GROUP_ID_USER]
    )
    command = "deltasol/dashboard/registry_cleanup"
    selection = {legacy.entity_id: legacy.unique_id}

    async def request(action, user=admin, **kwargs):
        return await native_dashboard_request(
            hass, user, command, entry_id=entry.entry_id, action=action, **kwargs
        )

    preview = await request("preview")
    assert preview["success"]
    row = next(
        item
        for item in preview["result"]["candidates"]
        if item["entity_id"] == legacy.entity_id
    )
    assert row["action"] == "hide" and row["can_disable"]
    assert not (await request("preview", user=resident))["success"]
    assert not (await request("hide", selection={legacy.entity_id: "foreign-id"}))[
        "success"
    ]
    assert (await request("hide", selection=selection))["success"]
    assert registry.async_get(legacy.entity_id).hidden_by.value == "integration"
    assert hass.states.get(legacy.entity_id) is not None
    assert (await request("restore", selection=selection))["success"]
    assert registry.async_get(legacy.entity_id).hidden_by is None
    assert (await request("disable", selection=selection))["success"]
    assert registry.async_get(legacy.entity_id).disabled_by.value == "integration"
    return legacy, request, selection


async def native_monitoring_lifecycle(hass, entry, registry):
    """Native registry disable/re-enable must change optional read demand."""
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.helpers import entity_registry as er

    uid = f"isolated-gateway_{SENSOR_UID}"
    sensor = registry.async_get_entity_id("sensor", "deltasol", uid)
    original = registry.async_get(sensor)
    assert original.disabled_by is None
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    static_uid = "isolated-gateway_7112_Display_Invertiert_configuration"
    unit_uid = "isolated-gateway_7112_TemperatureHysteresisSelector_configuration"
    static = registry.async_get_entity_id("switch", "deltasol", static_uid)
    unit = registry.async_get_entity_id("select", "deltasol", unit_uid)
    assert static and unit
    original_static = registry.async_get(static)
    original_unit = registry.async_get(unit)
    assert original_static.disabled_by is None and original_unit.disabled_by is None

    async def reload_healthy(*, automatic=False):
        Peer.temperature_missing = False
        started = time.monotonic()
        grants = Peer.grants
        previous = entry.runtime_data
        if automatic:
            # HA schedules a 30-second reload when an entity is re-enabled.
            # Do not manually reload as well: the queued native reload would
            # replace the parameter owner during the following fault test.
            async with asyncio.timeout(60):
                while (
                    entry.state is not ConfigEntryState.LOADED
                    or getattr(entry, "runtime_data", None) is previous
                ):
                    await asyncio.sleep(0.1)
        else:
            assert await hass.config_entries.async_reload(entry.entry_id)
        await await_parameter_start(entry)
        await hass.async_block_till_done()
        runtime = entry.runtime_data
        assert vbus_owner(runtime).last_update_success
        assert registry.async_get_entity_id("sensor", "deltasol", uid) == sensor
        row = registry.async_get(sensor)
        assert row.device_id == original.device_id and row.name == original.name
        print(
            "DEVELOPER_PERFORMANCE monitoring reload "
            f"grants={Peer.grants - grants} elapsed={time.monotonic() - started:.2f}s",
            flush=True,
        )
        return runtime.coordinator, vbus_owner(runtime)

    Peer.extra_lookups[semantic_hash("Sensor_Regler_S1_Wert_C")] = 225
    cleanup = None
    try:
        cleanup = await native_registry_cleanup_prepare(
            hass, entry, registry, original.device_id
        )
        registry.async_update_entity(sensor, disabled_by=er.RegistryEntryDisabler.USER)
        registry.async_update_entity(static, disabled_by=er.RegistryEntryDisabler.USER)
        registry.async_update_entity(unit, disabled_by=er.RegistryEntryDisabler.USER)
        telemetry, relay = await reload_healthy()
        assert registry.async_get(sensor).disabled_by == er.RegistryEntryDisabler.USER
        assert hass.states.get(sensor) is None
        if cleanup:
            legacy, _, _ = cleanup
            assert hass.states.get(legacy.entity_id) is None
            assert registry.async_get(legacy.entity_id).id == legacy.id
        before = (Peer.temperature_reads, Peer.temperature_parent_reads)
        Peer.temperature_missing = True
        await telemetry.async_refresh()
        await relay.async_refresh()
        assert relay.last_update_success
        assert SENSOR_UID not in telemetry.fallback_keys
        assert (Peer.temperature_reads, Peer.temperature_parent_reads) == before

        # A completed capture still requires a full refresh on reload.
        # Only subsequent routine polling may suspend an optional leaf.
        await relay.async_refresh()
        assert relay.last_update_success
        assert static_uid not in relay.data.configuration
        assert relay.data.property_quality(static_uid) == "monitoring_disabled"
        retained, stamp = relay.data.last_observation(static_uid)
        assert retained is not None and stamp is not None
        assert unit_uid in relay.data.configuration
        assert hass.states.get(static) is None and hass.states.get(unit) is None
        await relay.async_refresh()
        assert relay.data.last_observation(static_uid) == (retained, stamp)
        assert unit_uid in relay.data.configuration

        # The registry change must resume ordinary property demand even
        # before a reload recreates the native entity. No explicit scope.
        registry.async_update_entity(static, disabled_by=None)
        registry.async_update_entity(unit, disabled_by=None)
        await relay.async_refresh()
        assert relay.last_update_success
        assert static_uid in relay.data.configuration
        assert relay.data.last_observation(static_uid)[1] > stamp
        assert relay.data.configuration[static_uid].raw == Peer.settings[18260]

        if cleanup:
            legacy, request, selection = cleanup
            assert (await request("enable", selection=selection))["success"]
        registry.async_update_entity(sensor, disabled_by=None)
        telemetry, relay = await reload_healthy(automatic=True)
        if cleanup:
            legacy, _, _ = cleanup
            restored = registry.async_get(legacy.entity_id)
            assert restored.id == legacy.id and restored.device_id == legacy.device_id
            assert restored.disabled_by is None and restored.hidden_by is None
            assert hass.states.get(legacy.entity_id) is not None
            print("NATIVE_CONTRACT scoped registry cleanup reload PASS", flush=True)
        assert registry.async_get(sensor).disabled_by is None
        assert float(hass.states.get(sensor).state) == 42
        await relay.async_refresh()
        for uid, kind, entity_id, original_row in (
            (static_uid, "switch", static, original_static),
            (unit_uid, "select", unit, original_unit),
        ):
            assert uid in relay.data.configuration
            assert registry.async_get_entity_id(kind, "deltasol", uid) == entity_id
            row = registry.async_get(entity_id)
            assert row.device_id == original_row.device_id
            assert row.name == original_row.name and row.disabled_by is None
            state = hass.states.get(entity_id)
            assert state is not None and state.state not in ("unknown", "unavailable")
        Peer.temperature_missing = True
        before = Peer.temperature_reads
        parent_before = Peer.temperature_parent_reads
        await telemetry.async_refresh()

        def restored_measurement():
            state = hass.states.get(sensor)
            return (
                Peer.temperature_reads > before
                and state is not None
                and state.state == "43.7"
                and state.attributes.get("source") == "vbus"
            )

        measurement_attempts = {"opportunities": 0, "entered": 0, "after_operating": 0}
        original_measurement = relay._async_refresh_missing_measurements

        async def observed_measurement(*args, **kwargs):
            # Instrument only the native method's outcome; never change
            # admission, pacing, source data or the actual controller read.
            measurement_attempts["opportunities"] += 1
            measurement_attempts["after_operating"] += bool(
                kwargs.get("completed_operating")
            )
            entered = await original_measurement(*args, **kwargs)
            measurement_attempts["entered"] += entered is True
            return entered

        def restored_evidence():
            from datetime import UTC, datetime

            state = hass.states.get(sensor)
            live = telemetry.data or {}
            catalog = relay._configuration_catalog()
            plans, due, _ = relay._due_measurement_plans(
                relay.data.controller, live, catalog, http_failed=False
            )
            historical = telemetry.telemetry_observations.get(SENSOR_UID)
            return {
                "reads": Peer.temperature_reads - before,
                "parent_reads": Peer.temperature_parent_reads - parent_before,
                "live_route_present": SENSOR_UID in live,
                "historical_unit": historical[0].unit if historical else None,
                "catalogue_current": catalog is not None,
                "registry_enabled": registry.async_get(sensor).disabled_by is None,
                "fallback_plan": plans.get(SENSOR_UID),
                "due_plan": due.get(SENSOR_UID),
                "p1_deadline_seconds": relay.data.operational_deadline(
                    datetime.now(UTC), relay._operational_refresh_interval()
                ),
                "budget_wait_seconds": relay.api.parameter_load_wait(),
                "background_gap_seconds": relay._background_read_gap(),
                "cooldown_wait_seconds": relay.api.parameter_cooldown_remaining(
                    relay._background_read_gap()
                ),
                "measurement_attempts": dict(measurement_attempts),
                "capture_waiting": relay._capture_waiting,
                "fallback_keys": sorted(telemetry.fallback_keys),
                "state": state.state if state else None,
                "source": state.attributes.get("source") if state else None,
            }

        # Use the same bounded native outcome as the other measurement
        # journeys. A legitimate P1 turn must not be bypassed to force the
        # very first coordinator refresh, but P2 must actually read and publish.
        # Prove the fixture actually withdrew the exact field and that a
        # retained source is available to the production eligibility planner.
        # Diagnose a missing demand before spending the full native deadline.
        evidence = restored_evidence()
        assert not evidence["live_route_present"] and evidence["historical_unit"], (
            evidence
        )
        print(
            "NATIVE_MEASUREMENT reenabled monitoring demand " + json.dumps(evidence),
            flush=True,
        )
        with patch.object(
            relay, "_async_refresh_missing_measurements", observed_measurement
        ):
            await await_native_measurement_outcome(
                relay, "reenabled monitoring", restored_measurement, restored_evidence
            )
        assert Peer.temperature_reads > before
        assert float(hass.states.get(sensor).state) == 43.7
        assert hass.states.get(sensor).attributes["source"] == "vbus"
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        print(
            "NATIVE_CONTRACT DS-REL/PAR monitoring disable/re-enable PASS", flush=True
        )
    finally:
        Peer.observed_module_commands = False
        if cleanup:
            legacy, _, _ = cleanup
            registry.async_remove(legacy.entity_id)
        Peer.temperature_missing = False
        Peer.extra_lookups.pop(semantic_hash("Sensor_Regler_S1_Wert_C"), None)
        for entity_id in (sensor, static, unit):
            if registry.async_get(entity_id).disabled_by is not None:
                registry.async_update_entity(entity_id, disabled_by=None)


async def native_registry_rebuild_lifecycle(hass, entry, registry):
    """Prove reviewed reset through the actual HA registry and Recorder."""
    from datetime import UTC, datetime, timedelta

    from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
    from homeassistant.components.recorder import get_instance

    from custom_components.deltasol import sensor as sensor_platform

    assert callable(sensor_platform.native_registry_reset_plan)
    admin = await hass.auth.async_create_user(
        "Registry rebuild administrator", group_ids=[GROUP_ID_ADMIN]
    )
    resident = await hass.auth.async_create_user(
        "Registry rebuild resident", group_ids=[GROUP_ID_USER]
    )

    async def request(action, user=admin, **kwargs):
        return await native_dashboard_request(
            hass,
            user,
            "deltasol/dashboard/registry_cleanup",
            entry_id=entry.entry_id,
            action=action,
            **kwargs,
        )

    sensor_uid = f"isolated-gateway_{SENSOR_UID}"
    retained_id = registry.async_get_entity_id("sensor", "deltasol", sensor_uid)
    assert retained_id
    original = registry.async_get(retained_id)
    diagnostic_uid = f"{entry.entry_id}_http_communication"
    diagnostic_id = registry.async_get_entity_id("sensor", "deltasol", diagnostic_uid)
    assert diagnostic_id
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    command_rows = []
    observed_commands = Peer.observed_module_commands
    try:
        # Only isolated fixture registrations are removed. A retained sensor
        # and a customized obsolete command retain their native identities.
        registry.async_update_entity(
            retained_id,
            name="Registry rebuild retained measurement",
            icon="mdi:thermometer",
        )
        for key, name in (
            ("00_6651_7112_0200__000_1_0", None),
            ("00_6651_7112_0200__001_3_0", "Protected command evidence"),
        ):
            assert registry.async_get_entity_id("sensor", "deltasol", key) is None
            row = registry.async_get_or_create(
                "sensor",
                "deltasol",
                key,
                config_entry=entry,
                device_id=original.device_id,
                suggested_object_id="rebuild_" + key,
            )
            if name:
                registry.async_update_entity(row.entity_id, name=name)
            command_rows.append(row)
        obsolete, protected = command_rows
        Peer.observed_module_commands = True
        await entry.runtime_data.coordinator.async_refresh()
        await hass.async_block_till_done()
        assert all(
            row.unique_id in entry.runtime_data.coordinator.data for row in command_rows
        )
        await get_instance(hass).async_block_till_done()
        end = datetime.now(UTC)
        interval = {
            "entity_ids": [retained_id],
            "start_time": (end - timedelta(days=1)).isoformat(),
            "end_time": end.isoformat(),
            "include_start_time_state": False,
            "minimal_response": False,
            "no_attributes": False,
            "significant_changes_only": False,
        }

        async def history():
            response = await native_dashboard_request(
                hass, admin, "history/history_during_period", **interval
            )
            assert response["success"]
            return {
                (row["s"], row.get("lu", row.get("lc")))
                for row in response["result"][retained_id]
                if row.get("lu", row.get("lc")) is not None
            }

        before = await history()
        assert any(value in ("42", "42.0", "43.7") for value, _ in before)

        # Remove one real diagnostic registry entry to exercise recreation,
        # not only deletion and a successful config-entry reload.
        registry.async_remove(diagnostic_id)
        await hass.async_block_till_done()
        assert (
            registry.async_get_entity_id("sensor", "deltasol", diagnostic_uid) is None
        )
        response = await request("reset_preview")
        assert response["success"], response
        plan = response["result"]["reset"]
        assert obsolete.entity_id in {row["entity_id"] for row in plan["remove"]}, [
            row for row in plan["protected"] if row["entity_id"] == obsolete.entity_id
        ]
        assert protected.entity_id in {row["entity_id"] for row in plan["protected"]}
        assert {"kind": "sensor", "unique_id": diagnostic_uid} in plan[
            "expected_native"
        ]
        assert not (await request("reset_preview", user=resident))["success"]
        assert not (
            await request("reset", user=resident, confirmed=True, review=plan["review"])
        )["success"]
        assert not (await request("reset", review=plan["review"]))["success"]

        # A change made after preview invalidates the entire reviewed operation.
        registry.async_update_entity(obsolete.entity_id, name="Changed after preview")
        assert not (await request("reset", confirmed=True, review=plan["review"]))[
            "success"
        ]
        assert registry.async_get(obsolete.entity_id) is not None
        registry.async_update_entity(obsolete.entity_id, name=None)
        response = await request("reset_preview")
        assert response["success"], response
        plan = response["result"]["reset"]
        assert obsolete.entity_id in {row["entity_id"] for row in plan["remove"]}
        old_runtime = entry.runtime_data
        response = await request(
            "reset",
            confirmed=True,
            review=plan["review"],
            response_timeout=75,
        )
        assert response["success"], response
        result = response["result"]["result"]
        assert result["reload_succeeded"] and not result["failure"], result
        assert obsolete.entity_id in result["removed"]
        assert protected.entity_id not in result["removed"]
        assert entry.runtime_data is not old_runtime
        await await_parameter_start(entry)
        await hass.async_block_till_done()
        assert registry.async_get(obsolete.entity_id) is None
        assert (
            registry.async_get_entity_id("sensor", "deltasol", obsolete.unique_id)
            is None
        )
        retained = registry.async_get(retained_id)
        assert retained.id == original.id and retained.unique_id == sensor_uid
        assert retained.device_id == original.device_id
        assert retained.name == "Registry rebuild retained measurement"
        assert retained.icon == "mdi:thermometer"
        protected_after = registry.async_get(protected.entity_id)
        assert protected_after.id == protected.id
        assert protected_after.name == "Protected command evidence"
        rebuilt_id = registry.async_get_entity_id("sensor", "deltasol", diagnostic_uid)
        assert rebuilt_id and hass.states.get(rebuilt_id) is not None

        # The existing readback action is observational and survives native
        # reload. Assert this reviewed cohort independently of discovery
        # still converging on other controller properties.
        runtime = entry.runtime_data
        response = await request("reset_status")
        assert response["success"], response
        readback = response["result"]["result"]["registry_readback"]
        assert retained_id not in readback["retained_entities_changed"]
        assert protected.entity_id not in readback["retained_entities_changed"]
        assert obsolete.entity_id not in readback["removed_entities_reappeared"]
        assert {
            "kind": "sensor",
            "unique_id": diagnostic_uid,
            "entity_id": rebuilt_id,
        } in readback["rebuilt_native"]
        assert {"kind": "sensor", "unique_id": diagnostic_uid} not in readback[
            "pending_native_rebuild"
        ]
        assert entry.runtime_data is runtime
        assert not (await request("reset_status", user=resident))["success"]
        await get_instance(hass).async_block_till_done()
        assert before <= await history(), "Retained measurement lost Recorder history"
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        print("NATIVE_CONTRACT scoped registry rebuild and Recorder PASS", flush=True)
    finally:
        Peer.observed_module_commands = observed_commands
        if registry.async_get(retained_id) is not None:
            registry.async_update_entity(
                retained_id,
                name=original.name,
                icon=original.icon,
            )
        for row in command_rows:
            if registry.async_get(row.entity_id) is not None:
                registry.async_remove(row.entity_id)
        await entry.runtime_data.coordinator.async_refresh()


async def native_diagnostics_topology(hass, entry, registry):
    """Real HTTP packets to unobserved modules never create operational demand."""
    runtime = entry.runtime_data
    telemetry = runtime.coordinator
    relay = vbus_owner(runtime)
    entities = {
        kind: registry.async_get_entity_id(
            "sensor", "deltasol", f"{entry.entry_id}_{kind}"
        )
        for kind in ("http_communication", "vbus_communication", "vbus_performance")
    }
    assert all(entities.values())
    devices = {registry.async_get(entity).device_id for entity in entities.values()}
    assert len(devices) == 1
    assert all(
        registry.async_get(entity).entity_category.value == "diagnostic"
        for entity in entities.values()
    )
    original = (
        Peer.all_packet_timestamps,
        Peer.packet_timestamp,
        Peer.snapshot_timestamp,
    )
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    try:
        Peer.packet_timestamp = int(time.time())
        Peer.snapshot_timestamp = Peer.packet_timestamp
        Peer.all_packet_timestamps = True
        Peer.unused_module_commands = True
        await telemetry.async_refresh()
        await hass.async_block_till_done()
        excluded = telemetry.unobserved_module_keys
        assert len(excluded) == 104, sorted(excluded)
        assert excluded <= telemetry.stale_http_keys
        assert not excluded & telemetry.telemetry_observations.keys()
        assert not excluded & telemetry.action_telemetry.keys()
        assert all(
            registry.async_get_entity_id(
                "sensor", "deltasol", f"isolated-gateway_{key}"
            )
            is None
            for key in excluded
        )
        http = hass.states.get(entities["http_communication"])
        assert http.state == "connected"
        assert (
            http.attributes["desired_poll_interval_seconds"]
            == telemetry.http_timing.minimum_interval
        )
        assert (
            http.attributes["effective_poll_interval_seconds"]
            == telemetry.update_interval.total_seconds()
        )
        assert (
            http.attributes["effective_poll_interval_seconds"]
            >= telemetry.http_timing.minimum_interval
        )
        assert http.attributes["unobserved_module_field_count"] == 104
        assert http.attributes["module_presence"] == {
            "0x6651": "source_observed",
            **{f"0x{address:04X}": "not_observed" for address in range(0x6652, 0x6656)},
        }
        assert http.attributes["last_duration_seconds"] >= 0
        assert http.attributes["successful_polls"] >= 1
        assert not http.attributes["recovery_reason"]
        from custom_components.deltasol import sensor as sensor_platform

        with patch.object(
            sensor_platform,
            "http_communication_summary",
            wraps=sensor_platform.http_communication_summary,
        ) as summary:
            telemetry.async_update_listeners()
            assert summary.call_count == 1
        assert (
            hass.states.get(entities["vbus_performance"]).attributes["periodic"]
            == runtime.performance_test.periodic
        )
        before = (Peer.temperature_reads, Peer.module_temperature_reads, Peer.hqm_reads)
        await relay.async_refresh()
        assert before == (
            Peer.temperature_reads,
            Peer.module_temperature_reads,
            Peer.hqm_reads,
        )
        vbus = hass.states.get(entities["vbus_communication"])
        assert vbus.attributes["successful_sessions"] > 0
        assert vbus.attributes["phase_timings"]["session"]["average_seconds"] >= 0
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        print(
            "NATIVE_CONTRACT 104 excluded module fields and native diagnostics PASS",
            flush=True,
        )
        await native_legacy_command_history(hass, entry, registry, excluded)
    finally:
        Peer.unused_module_commands = False
        (
            Peer.all_packet_timestamps,
            Peer.packet_timestamp,
            Peer.snapshot_timestamp,
        ) = original
        await telemetry.async_refresh()
        await hass.async_block_till_done()


async def native_legacy_command_history(hass, entry, registry, excluded):
    """Model the field upgrade: preserve a real legacy route without live authority."""
    from datetime import UTC, datetime, timedelta

    from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER

    from custom_components.deltasol.dashboard import dashboard_objects, enabled

    telemetry = entry.runtime_data.coordinator
    key = next(
        key for key in sorted(excluded) if key.endswith("6652_7112_0200__000_1_0")
    )
    endpoint = telemetry.data[key]
    stamp = datetime.now(UTC) - timedelta(hours=1)
    source = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
    )
    assert source
    registered = registry.async_get_or_create(
        "sensor",
        "deltasol",
        key,
        config_entry=entry,
        device_id=registry.async_get(source).device_id,
        suggested_object_id="historical_module_command",
    )
    registry.async_update_entity(registered.entity_id, name="Legacy command")
    # Seed only the pre-upgrade historical observation. The current endpoint
    # itself comes from a real peer HTTP packet; no live capability is injected.
    telemetry.telemetry_observations = {
        **telemetry.telemetry_observations,
        key: (endpoint, stamp),
    }
    try:
        await telemetry.async_refresh()
        await hass.async_block_till_done()
        assert float(hass.states.get(registered.entity_id).state) == endpoint.value
        assert (
            hass.states.get(registered.entity_id).attributes["freshness"]
            == "stale_last_known"
        )
        assert telemetry.telemetry_observations[key][1] == stamp
        assert telemetry.module_route_presence[key] == "not_observed"
        users = []
        if enabled(entry) and entry.options.get("show_engineering"):
            for group in (GROUP_ID_ADMIN, GROUP_ID_USER):
                users.append(
                    await hass.auth.async_create_user(
                        "Legacy source qualification", group_ids=[group]
                    )
                )

        def verify_projection():
            for user in users:
                rows = [
                    row
                    for installation in dashboard_objects(hass, user)
                    if installation["id"] == entry.entry_id
                    for asset in installation["objects"]
                    for row in asset["capabilities"]
                    if row["entity_id"] == registered.entity_id
                ]
                if not user.is_admin:
                    assert not rows
                    continue
                (row,) = rows
                assert row["availability"] == "available"
                assert row["role"] == "module_command" and not row["control"]
                assert row["depth"] == "engineering" and row["transport_only"]
                assert row["last_observed_at"] == stamp.isoformat()
                assert float(row["last_observed_value"]) == endpoint.value
                assert row["name"] == "Legacy command"
                native = hass.states.get(registered.entity_id)
                assert native.attributes["Measurement status"] == "module_not_observed"
                assert native.attributes["freshness"] == "stale_last_known"

        verify_projection()
        # A healthy poll may omit the historical command packet altogether.
        # Its identity and classification survive, without renewing its value.
        Peer.unused_module_commands = False
        await telemetry.async_refresh()
        await hass.async_block_till_done()
        assert key not in telemetry.data
        assert telemetry.module_route_presence[key] == "not_observed"
        assert telemetry.telemetry_observations[key][1] == stamp
        assert float(hass.states.get(registered.entity_id).state) == endpoint.value
        assert (
            hass.states.get(registered.entity_id).attributes["freshness"]
            == "stale_last_known"
        )
        current = registry.async_get(registered.entity_id)
        assert current.unique_id == key and current.name == "Legacy command"
        assert current.device_id == registered.device_id
        assert current.hidden_by is None and current.disabled_by is None
        verify_projection()
        print("NATIVE_CONTRACT legacy absent module history PASS", flush=True)
    finally:
        registry.async_remove(registered.entity_id)
        telemetry.telemetry_observations = {
            field: observation
            for field, observation in telemetry.telemetry_observations.items()
            if field != key
        }


async def native_temperature_fallback(hass, entry, registry):
    """DS-REL-01/03/04: shared exact HTTP/VBus identity and recovery journey."""
    from homeassistant.exceptions import HomeAssistantError

    await native_diagnostics_topology(hass, entry, registry)
    # Missing temperature in a healthy HTTP snapshot, with a live
    # controller packet still present. Exercise the real fallback
    # through normal relay refresh, no new entity or writer.
    runtime = entry.runtime_data
    telemetry = runtime.coordinator
    relay = vbus_owner(runtime)
    sensor = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
    )
    assert sensor
    original = registry.async_get(sensor)
    assert original and original.device_id

    def assert_same_native_entity():
        current = registry.async_get(sensor)
        assert current and current.id == original.id
        assert current.unique_id == original.unique_id
        assert current.device_id == original.device_id
        assert current.entity_id == original.entity_id

    async def await_measurement_read(
        counter, previous, entity_id, value, freshness, *, mapping=None
    ):
        def observed():
            state = hass.states.get(entity_id)
            return (
                counter() > previous
                and state.state not in ("unknown", "unavailable")
                and float(state.state) == value
                and state.attributes["source"] == "vbus"
                and state.attributes["freshness"] == freshness
                and (
                    mapping is None
                    or state.attributes.get("source_mapping", "").endswith(mapping)
                )
            )

        def evidence():
            state = hass.states.get(entity_id)
            return {
                "reads": counter() - previous,
                "expected": (value, freshness, mapping),
                "state": state.state,
                "source": state.attributes.get("source"),
                "source_mapping": state.attributes.get("source_mapping"),
                "freshness": state.attributes.get("freshness"),
            }

        await await_native_measurement_outcome(relay, entity_id, observed, evidence)

    assert_same_native_entity()
    Peer.extra_lookups[semantic_hash("Sensor_Regler_S1_Wert_C")] = 225
    before = Peer.temperature_reads
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    original_temperature = Peer.temperature
    await relay.async_refresh()
    assert Peer.temperature_reads == before
    try:
        Peer.temperature_missing = True
        await telemetry.async_refresh()
        assert SENSOR_UID not in telemetry.data
        from custom_components import deltasol

        original_refresh = deltasol.refresh_relay_modes
        routine_seen = False
        scopes = []

        async def verify_routine(*args, **kwargs):
            nonlocal routine_seen
            scope = kwargs["scope"]
            scopes.append(
                (scope.routine, scope.rotate_inventory, scope.relays, len(scope.names))
                if scope
                else None
            )
            if not scope or not scope.rotate_inventory:
                # Restored controls and foreground work own earlier turns.
                return await original_refresh(*args, **kwargs)
            assert scope.routine
            state = hass.states.get(sensor)
            metrics = kwargs["grant_metrics"]
            sessions = metrics["sessions"]
            result = await original_refresh(*args, **kwargs)
            if metrics["sessions"] > sessions:
                # Check the value observed BEFORE an actual optional grant.
                # A budget-deferred plan is not a performed inventory read.
                assert float(state.state) == 43.7, (state.state, state.attributes)
                assert state.attributes["source"] == "vbus", state.attributes
                routine_seen = True
            return result

        with (
            patch.object(relay, "_last_full_attempt", overdue_inventory(relay)),
            patch.object(deltasol, "refresh_relay_modes", verify_routine),
            patch.object(
                relay,
                "_async_refresh_missing_measurements",
                wraps=relay._async_refresh_missing_measurements,
            ) as fallback,
        ):
            # A restored entry can have legitimate higher-priority reads or
            # a capture/commissioning handoff before the admitted P3 turn.
            # Do not bypass these contracts to force the first refresh.
            try:
                async with asyncio.timeout(30):
                    while not routine_seen:
                        await relay.async_refresh()
                        assert relay.last_update_success, relay.last_exception
                        if not routine_seen:
                            await asyncio.sleep(0.1)
            except TimeoutError as error:
                raise AssertionError(
                    "Temperature fallback did not precede an admitted inventory turn",
                    {
                        "scopes": scopes,
                        "fallback_calls": fallback.await_count,
                        "priority_work": relay.has_priority_control_work(),
                        "commissioning": relay._commissioning,
                        "capture_waiting": relay._capture_waiting,
                        "transport": relay.api.parameter_transport_health(),
                    },
                ) from error
        assert routine_seen
        print(
            f"NATIVE_MEASUREMENT fallback calls={fallback.await_count} "
            f"wire_reads={Peer.temperature_reads - before}",
            flush=True,
        )
        assert Peer.temperature_reads > before
        assert float(hass.states.get(sensor).state) == 43.7
        assert hass.states.get(sensor).attributes["source"] == "vbus"
        assert_same_native_entity()
        assert SENSOR_UID not in telemetry.data
        Peer.temperature_refused = True
        await await_measurement_read(
            lambda: Peer.temperature_reads,
            Peer.temperature_reads,
            sensor,
            43.7,
            "stale_last_known",
        )
        assert float(hass.states.get(sensor).state) == 43.7
        assert hass.states.get(sensor).attributes["freshness"] == "stale_last_known"
        assert_same_native_entity()
        # The native state and persisted observation must retain identical evidence.
        retained, stamp = telemetry.telemetry_observations[SENSOR_UID]
        assert retained.value == 43.7 and stamp
        assert retained.parameter_mapping.endswith("/225")
        Peer.temperature_missing = False
        await telemetry.async_refresh()
        assert float(hass.states.get(sensor).state) == 42
        assert hass.states.get(sensor).attributes["source"] == "http"
        assert_same_native_entity()
        before = Peer.temperature_reads
        await relay.async_refresh()
        assert Peer.temperature_reads == before
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        assert (
            registry.async_get_entity_id(
                "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
            )
            == sensor
        )
        # A present but invalid scalar is missing usable evidence. A valid
        # incompatible unit instead blocks fallback; do not hide conflicts.
        Peer.temperature_refused = False
        Peer.temperature = (None, "°C")
        await telemetry.async_refresh()
        assert SENSOR_UID in telemetry.data
        before = Peer.temperature_reads
        await await_measurement_read(
            lambda: Peer.temperature_reads, before, sensor, 43.7, "unknown"
        )
        assert Peer.temperature_reads > before
        assert float(hass.states.get(sensor).state) == 43.7
        assert hass.states.get(sensor).attributes["source"] == "vbus"
        Peer.temperature = (3.0, "bar")
        await telemetry.async_refresh()
        before = Peer.temperature_reads
        await relay.async_refresh()
        assert Peer.temperature_reads == before
        assert float(hass.states.get(sensor).state) == 43.7
        assert hass.states.get(sensor).attributes["freshness"] == "stale_last_known"
        Peer.temperature = original_temperature
        await telemetry.async_refresh()
        assert float(hass.states.get(sensor).state) == 42
        assert hass.states.get(sensor).attributes["source"] == "http"
        # Cached but present is neither fresh action authority nor missing
        # measurement demand. It must not activate source-loss recovery.
        # Automatic calibration may legitimately change ordinary cadence.
        Peer.temperature_refused = False
        Peer.packet_timestamp = int(time.time())
        Peer.snapshot_timestamp = Peer.packet_timestamp
        await telemetry.async_refresh()
        assert float(hass.states.get(sensor).state) == 42
        Peer.snapshot_timestamp += 30
        await telemetry.async_refresh()
        assert SENSOR_UID in telemetry.data
        assert SENSOR_UID in telemetry.stale_http_keys
        assert float(hass.states.get(sensor).state) == 42
        attributes = hass.states.get(sensor).attributes
        assert attributes["freshness"] == "cached"
        assert attributes["packet_age_seconds"] == 30
        first_receipt = attributes["observed_at"]
        Peer.packet_timestamp += 1
        await telemetry.async_refresh()
        attributes = hass.states.get(sensor).attributes
        assert attributes["packet_age_seconds"] == 29
        assert attributes["freshness"] == "cached"
        receipt = attributes["observed_at"]
        assert receipt > first_receipt
        await telemetry.async_refresh()
        assert hass.states.get(sensor).attributes["observed_at"] == receipt
        assert SENSOR_UID not in telemetry.action_telemetry
        assert not telemetry.http_recovery_reason
        assert (
            telemetry.update_interval.total_seconds()
            >= telemetry.http_timing.minimum_interval
        )
        before = Peer.temperature_reads
        await relay.async_refresh()
        assert Peer.temperature_reads == before
        assert float(hass.states.get(sensor).state) == 42
        assert hass.states.get(sensor).attributes["source"] == "http"
        print("NATIVE_CONTRACT cached HTTP no extra VBus demand PASS", flush=True)
        Peer.temperature_missing = True
        await telemetry.async_refresh()
        assert SENSOR_UID not in telemetry.data
        original_read = relay.api.read_configuration_batch
        original_fallback = relay._async_refresh_missing_measurements
        original_job = deltasol.run_parameter_job
        ready = asyncio.Event()
        release = asyncio.Event()
        completed = asyncio.Event()
        fallback_tasks = set()
        owner = None
        evidence = {}

        def measurement_evidence():
            state = hass.states.get(sensor)
            observation = telemetry.telemetry_observations.get(SENSOR_UID)
            catalogue = runtime.catalogue_identity
            return {
                "state": state.state,
                "source": state.attributes.get("source"),
                "freshness": state.attributes.get("freshness"),
                "fallback": SENSOR_UID in telemetry.fallback_keys,
                "http_present": SENSOR_UID in telemetry.data,
                "http_revision": telemetry.http_revision,
                "observation": repr(observation),
                "catalogue_digest": catalogue[2].digest if catalogue else None,
            }

        async def observe_measurement(*args, **kwargs):
            task = asyncio.current_task()
            fallback_tasks.add(task)
            try:
                return await original_fallback(*args, **kwargs)
            finally:
                fallback_tasks.discard(task)
                if task is owner and not completed.is_set():
                    evidence["after_fallback"] = measurement_evidence()
                    completed.set()

        async def held_measurement(hass_arg, operation, *args):
            nonlocal owner
            task = asyncio.current_task()
            target = (
                owner is None
                and task in fallback_tasks
                and parameter_read_job_contains(
                    operation, original_read, args, "Sensor_Regler_S1_Wert_C"
                )
            )
            if target:
                owner = task
                evidence["before_wire"] = measurement_evidence()
            result = await original_job(hass_arg, operation, *args)
            if target:
                row = result.get("Sensor_Regler_S1_Wert_C")
                evidence["wire_result"] = (
                    (row.status, row.index, row.value) if row else None
                )
                evidence["after_wire"] = measurement_evidence()
                ready.set()
                await asyncio.wait_for(release.wait(), 10)
            return result

        async def drive_refresh(stop):
            # A normal refresh may legitimately serve earlier priority work.
            # Drive the existing scheduler, not a private read or forced grant.
            while not stop.is_set():
                await relay.async_refresh()
                assert relay.last_update_success, relay.last_exception
                if not stop.is_set():
                    await asyncio.sleep(0.1)

        async def overlap_measurement(recover):
            nonlocal owner
            owner = None
            ready.clear()
            release.clear()
            completed.clear()
            evidence.clear()
            before = Peer.temperature_reads
            with (
                patch.object(
                    relay, "_async_refresh_missing_measurements", observe_measurement
                ),
                patch.object(deltasol, "run_parameter_job", held_measurement),
            ):
                refresh = asyncio.create_task(drive_refresh(release))
                try:
                    try:
                        await asyncio.wait_for(ready.wait(), 10)
                    except TimeoutError as error:
                        raise AssertionError(
                            "No intercepted native temperature read",
                            {
                                "recover": recover,
                                "wire_reads": Peer.temperature_reads - before,
                                "measurement": measurement_evidence(),
                                "priority_work": relay.has_priority_control_work(),
                                "pending_names": sorted(relay._pending_names),
                                "pending_relays": sorted(relay._pending_relay_recovery),
                                "transport": relay.api.parameter_transport_health(),
                            },
                        ) from error
                    assert Peer.temperature_reads > before, evidence
                    if recover:
                        Peer.packet_timestamp = Peer.snapshot_timestamp
                        Peer.temperature_missing = False
                    else:
                        Peer.snapshot_timestamp += 5
                    await telemetry.async_refresh()
                    evidence["after_http"] = measurement_evidence()
                    assert (SENSOR_UID in telemetry.data) is recover, evidence
                    if not recover:
                        assert (
                            telemetry.http_poll_evidence["sessions_before"] is not None
                        ), evidence
                finally:
                    release.set()
                    await refresh
                # A scheduled refresh need not own the intercepted read.
                # Require the exact native P2 coroutine to publish its result.
                await asyncio.wait_for(completed.wait(), 10)
            assert evidence["wire_result"] == ("read", 225, 437), evidence
            outcome = evidence["after_fallback"]
            expected = 42 if recover else 43.7
            source = "http" if recover else "vbus"
            assert outcome["state"] not in ("unknown", "unavailable"), evidence
            assert float(outcome["state"]) == expected, evidence
            assert outcome["source"] == source, evidence
            state = hass.states.get(sensor)
            assert state.state not in ("unknown", "unavailable"), evidence
            assert float(state.state) == expected, evidence
            assert state.attributes["source"] == source, evidence
            print(
                f"NATIVE_MEASUREMENT overlapping HTTP recover={recover} "
                f"wire={evidence['wire_result']} source={source} value={expected} PASS",
                flush=True,
            )

        # The exact real VBus response must survive an intervening HTTP poll
        # in which this temperature remains missing.
        await overlap_measurement(False)
        assert not any(
            key.startswith("00_0010_7112_") for key in telemetry.action_telemetry
        )
        # The same race must prefer an HTTP packet that actually recovered.
        await overlap_measurement(True)
        assert SENSOR_UID not in telemetry.fallback_keys
        # The same exact demand must survive a poll while waiting to acquire
        # the serialized grant, but HTTP recovery must prevent the read.
        # Let the normal coordinator finish admitted priority work first.
        # Synchronize on the actual due measurement grant, not on a private
        # call made while holding the lock that the priority owner needs.
        from contextlib import asynccontextmanager

        planned = asyncio.Event()
        resume = asyncio.Event()
        entering = asyncio.Event()
        original_fallback = relay._async_refresh_missing_measurements
        original_due = relay._due_measurement_plans
        original_slot = deltasol.parameter_read_slot
        fallback_tasks = set()
        admitted_tasks = set()
        slot_results = []

        async def observe_fallback(*args, **kwargs):
            task = asyncio.current_task()
            fallback_tasks.add(task)
            try:
                return await original_fallback(*args, **kwargs)
            finally:
                fallback_tasks.discard(task)
                admitted_tasks.discard(task)

        def observe_due(*args, **kwargs):
            result = original_due(*args, **kwargs)
            task = asyncio.current_task()
            if task in fallback_tasks and SENSOR_UID in result[1]:
                admitted_tasks.add(task)
            return result

        @asynccontextmanager
        async def hold_admitted_slot(owner, *args, **kwargs):
            measurement = (
                owner is relay._lock and asyncio.current_task() in admitted_tasks
            )
            if measurement:
                planned.set()
                await resume.wait()
                entering.set()
            async with original_slot(owner, *args, **kwargs) as admitted:
                if measurement:
                    slot_results.append(admitted)
                yield admitted

        for recover in (False, True):
            planned.clear()
            resume.clear()
            entering.clear()
            slot_results.clear()
            queued = None
            with (
                patch.object(
                    relay, "_async_refresh_missing_measurements", observe_fallback
                ),
                patch.object(relay, "_due_measurement_plans", observe_due),
                patch.object(deltasol, "parameter_read_slot", hold_admitted_slot),
            ):
                try:
                    before = Peer.temperature_reads
                    Peer.temperature_missing = True
                    Peer.snapshot_timestamp += 30
                    await telemetry.async_refresh()
                    assert SENSOR_UID not in telemetry.data
                    queued = asyncio.create_task(drive_refresh(resume))
                    try:
                        await asyncio.wait_for(planned.wait(), 10)
                    except TimeoutError as error:
                        raise AssertionError(
                            "No admitted temperature fallback grant",
                            {
                                "recover": recover,
                                "priority_work": relay.has_priority_control_work(),
                                "pending_names": sorted(relay._pending_names),
                                "pending_relays": sorted(relay._pending_relay_recovery),
                                "stale_http_keys": sorted(telemetry.stale_http_keys),
                                "transport": relay.api.parameter_transport_health(),
                            },
                        ) from error
                    async with relay._lock:
                        resume.set()
                        await asyncio.wait_for(entering.wait(), 10)
                        Peer.snapshot_timestamp += 5
                        if recover:
                            Peer.packet_timestamp = Peer.snapshot_timestamp
                            Peer.temperature_missing = False
                        await telemetry.async_refresh()
                        assert (SENSOR_UID in telemetry.data) is recover
                        assert Peer.temperature_reads == before
                finally:
                    resume.set()
                    if queued is not None:
                        await queued
            print(
                f"NATIVE_MEASUREMENT queued fallback recover={recover} "
                f"admissions={slot_results} reads={Peer.temperature_reads - before}",
                flush=True,
            )
            if recover:
                assert Peer.temperature_reads == before, (
                    before,
                    Peer.temperature_reads,
                    telemetry.http_revision,
                    sorted(telemetry.stale_http_keys),
                )
            else:
                # Preserve actual demand through any valid scheduling turns.
                await await_measurement_read(
                    lambda: Peer.temperature_reads, before, sensor, 43.7, "unknown"
                )
                assert float(hass.states.get(sensor).state) == 43.7
                assert hass.states.get(sensor).attributes["source"] == "vbus"
                Peer.packet_timestamp = Peer.snapshot_timestamp
                Peer.temperature_missing = False
                await telemetry.async_refresh()
            assert float(hass.states.get(sensor).state) == 42
            assert hass.states.get(sensor).attributes["source"] == "http"
            assert SENSOR_UID not in telemetry.fallback_keys
        from custom_components.deltasol.diagnostics import (
            async_get_config_entry_diagnostics,
        )

        diagnostic = await async_get_config_entry_diagnostics(hass, entry)
        report = diagnostic["telemetry"]
        assert report["last_http_poll"]["received_at"]
        assert report["poll_interval_seconds"] > 0
        assert any(
            row["source_address"] == "7112"
            and row["command"] == "0100"
            and row["http_packet_age_seconds"] == 0
            for row in report["fields"]
        )
        # The bulk service fails while its identity endpoint remains
        # reachable. Only the temperature may recover; no live controls.
        expected = set(relay.data.capabilities) | set(relay.data.configuration)
        Peer.deny_http_data = True
        await telemetry.async_refresh()
        assert not telemetry.last_update_success
        before = Peer.temperature_reads
        revision = telemetry.http_revision
        await relay.async_refresh()
        assert not relay.last_update_success
        state = hass.states.get(sensor)
        assert state.state not in ("unknown", "unavailable"), (
            "HTTP-only temperature fallback lost",
            {
                "state": state.state,
                "control_recovery": relay._control_recovery,
                "pending_relays": sorted(relay._pending_relay_recovery),
                "temperature_reads": Peer.temperature_reads - before,
                "http_revision_before": revision,
                "http_revision_after": telemetry.http_revision,
                "fallback_present": SENSOR_UID in telemetry.fallback_keys,
                "transport": relay.api.parameter_transport_health(),
            },
        )
        assert float(state.state) == 43.7
        assert state.attributes["source"] == "vbus"
        # Identity unavailable: fail closed, no new VBus reads.
        Peer.deny_http = True
        before = Peer.temperature_reads
        await telemetry.async_refresh()
        await relay.async_refresh()
        assert Peer.temperature_reads == before
        assert float(hass.states.get(sensor).state) == 43.7
        assert hass.states.get(sensor).attributes["freshness"] == "stale_last_known"
        # A real identity loss, unlike delayed packets, must close command
        # admission. Exercise the native service without a peer mutation.
        control = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
        assert control and hass.states.get(control).state == "unavailable"
        wanted = "Off" if Peer.mode == 2 else "Auto"
        try:
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": control, "option": wanted},
                blocking=True,
            )
        except HomeAssistantError:
            pass  # HA may reject an unavailable native entity directly.
        assert hass.states.get(control).state == "unavailable"
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        Peer.deny_http = False
        Peer.deny_http_data = False
        Peer.packet_timestamp = Peer.snapshot_timestamp + 1
        Peer.snapshot_timestamp = Peer.packet_timestamp
        await telemetry.async_refresh()
        assert float(hass.states.get(sensor).state) == 42
        assert hass.states.get(sensor).attributes["source"] == "http"
        # Restore the complete native cohort through ordinary HA polling
        # before starting the independent module binding cases.
        await await_native_control_recovery(relay, expected)
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        # Exact module children use the same existing live read owner.
        # A second HTTP route for that input must not cause another entity/read.
        Peer.packet_timestamp = None
        Peer.snapshot_timestamp = None
        Peer.extra_lookups[semantic_hash("Sensor_Modul1_S1_Wert_C")] = 920
        Peer.module_temperature_packets = {
            "7E61": (39.0, "°C"),
            "7113": (39.0, "°C"),
        }
        direct = "00_0010_7E61_0100__000_2_0"
        aggregate = "00_0010_7113_0100__000_2_0"
        await telemetry.async_refresh()
        await hass.async_block_till_done()
        entity = registry.async_get_entity_id(
            "sensor", "deltasol", f"isolated-gateway_{direct}"
        )
        assert entity and float(hass.states.get(entity).state) == 39
        module_sensor = registry.async_get_entity_id(
            "sensor", "deltasol", f"isolated-gateway_{EM_SENSOR_UID}"
        )
        assert module_sensor
        assert (
            registry.async_get(entity).device_id
            == registry.async_get(module_sensor).device_id
        )
        from homeassistant.helpers import device_registry as dr

        identifiers = {
            identifier
            for device in dr.async_entries_for_config_entry(
                dr.async_get(hass), entry.entry_id
            )
            for identifier in device.identifiers
        }
        assert ("deltasol", "vbus:isolated-gateway/00/7E61") not in identifiers
        assert ("deltasol", "vbus:isolated-gateway/00/7113") not in identifiers
        assert (
            registry.async_get_entity_id(
                "sensor", "deltasol", f"isolated-gateway_{aggregate}"
            )
            is None
        )
        # Simulate a previously registered aggregate-route entity. Keep its
        # identity, device, custom name and usable state for old automations.
        old_transport = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("deltasol", "isolated-gateway_legacy_aggregate")},
            name="Legacy aggregate",
        )
        historical = registry.async_get_or_create(
            "sensor",
            "deltasol",
            aggregate,
            config_entry=entry,
            device_id=old_transport.id,
            suggested_object_id="historical_module_temperature",
        )
        registry.async_update_entity(historical.entity_id, name="Historical input")
        before = Peer.module_temperature_reads
        # A registry-only change must be reconciled even with unchanged
        # packet metadata. Subsequent value refreshes must not rebuild it.
        await hass.async_block_till_done()
        await telemetry.async_refresh()
        await hass.async_block_till_done()
        await telemetry.async_refresh()
        await hass.async_block_till_done()
        from custom_components.deltasol import sensor as sensor_platform

        with patch.object(
            sensor_platform,
            "canonical_sensor_groups",
            wraps=sensor_platform.canonical_sensor_groups,
        ) as rebuild:
            revision = telemetry.structure_revision
            Peer.module_temperature_packets = {
                "7E61": (39.5, "°C"),
                "7113": (39.5, "°C"),
            }
            await telemetry.async_refresh()
            await hass.async_block_till_done()
            assert telemetry.structure_revision == revision
            assert rebuild.call_count == 0
            assert float(hass.states.get(entity).state) == 39.5
            assert float(hass.states.get(historical.entity_id).state) == 39.5
            Peer.module_temperature_packets = {
                "7E61": (39.0, "°C"),
                "7113": (39.0, "°C"),
            }
            await telemetry.async_refresh()
            await hass.async_block_till_done()
            assert telemetry.structure_revision == revision
            assert rebuild.call_count == 0
        await relay.async_refresh()
        assert Peer.module_temperature_reads == before
        Peer.module_temperature_packets.pop("7E61")
        await telemetry.async_refresh()
        await hass.async_block_till_done()
        assert float(hass.states.get(entity).state) == 39
        alias = registry.async_get(historical.entity_id)
        assert alias.hidden_by is None
        assert alias.options["deltasol"]["canonical_alias_of"] == (
            registry.async_get(entity).unique_id
        )
        assert not alias.options["deltasol"].get("canonical_hidden")
        assert alias.disabled_by is None and alias.name == "Historical input"
        assert alias.device_id == historical.device_id == old_transport.id
        assert dr.async_get(hass).async_get(old_transport.id)
        assert float(hass.states.get(alias.entity_id).state) == 39
        from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER

        from custom_components.deltasol.dashboard import dashboard_objects, enabled

        # The archive developer journey has the actual panel enabled.
        if enabled(entry):
            for group in (GROUP_ID_ADMIN, GROUP_ID_USER):
                user = await hass.auth.async_create_user(
                    "Canonical projection qualification", group_ids=[group]
                )
                view = next(
                    row
                    for row in dashboard_objects(hass, user)
                    if row["id"] == entry.entry_id
                )
                ids = [
                    row["entity_id"]
                    for asset in view["objects"]
                    for row in asset["capabilities"]
                ]
                assert ids.count(entity) == 1 and alias.entity_id not in ids
                assert old_transport.id not in {
                    asset["id"] for asset in view["objects"]
                }
        await relay.async_refresh()
        assert Peer.module_temperature_reads == before
        Peer.module_temperature_packets.clear()
        await telemetry.async_refresh()
        await await_measurement_read(
            lambda: Peer.module_temperature_reads, before, entity, 38.1, "unknown"
        )
        print(
            f"NATIVE_MEASUREMENT module fallback reads="
            f"{Peer.module_temperature_reads - before}",
            flush=True,
        )
        assert float(hass.states.get(entity).state) == 38.1
        assert hass.states.get(entity).attributes["source"] == "vbus"
        assert telemetry.equivalent_sensor_routes[direct] == direct
        assert telemetry.equivalent_sensor_routes[aggregate] == direct
        assert float(hass.states.get(alias.entity_id).state) == 38.1
        assert hass.states.get(alias.entity_id).attributes["source"] == "vbus"
        Peer.module_temperature_packets = {"7113": (40.0, "°C")}
        await telemetry.async_refresh()
        assert float(hass.states.get(entity).state) == 40
        assert hass.states.get(entity).attributes["source"] == "http"
        assert float(hass.states.get(alias.entity_id).state) == 40
        assert hass.states.get(alias.entity_id).attributes["source"] == "http"
        assert registry.async_get(alias.entity_id).hidden_by is None
        assert registry.async_get(alias.entity_id).name == "Historical input"
        before = Peer.module_temperature_reads
        await relay.async_refresh()
        assert Peer.module_temperature_reads == before
        Peer.module_temperature_packets.clear()
        Peer.em_present = False
        await telemetry.async_refresh()
        await relay.async_refresh()
        assert Peer.module_temperature_reads == before
        # Both registered projections retain the same previously accepted
        # HTTP observation after physical source loss, not an earlier VBus read.
        for projection in (entity, alias.entity_id):
            state = hass.states.get(projection)
            assert float(state.state) == 40, (projection, state.state, state.attributes)
            assert state.attributes["freshness"] == "stale_last_known"
            assert state.attributes["source"] == "http"
        http_diagnostic = registry.async_get_entity_id(
            "sensor", "deltasol", f"{entry.entry_id}_http_communication"
        )
        assert (
            hass.states.get(http_diagnostic).attributes["module_presence"]["0x6651"]
            == "previously_observed_unavailable"
        )
        # Passive rediscovery of a real module must preserve its native entity.
        Peer.em_present = True
        Peer.module_temperature_packets = {"7113": (40.0, "°C")}
        await telemetry.async_refresh()
        await hass.async_block_till_done()
        assert (
            registry.async_get_entity_id(
                "sensor", "deltasol", f"isolated-gateway_{direct}"
            )
            == entity
        )
        assert float(hass.states.get(entity).state) == 40
        assert (
            hass.states.get(http_diagnostic).attributes["module_presence"]["0x6651"]
            == "source_observed"
        )
        # The same historical contract applies without a parameter fallback.
        # A simultaneous conflict has no common native value; a subsequent
        # accepted aggregate-only packet must be retained for BOTH aliases.
        Peer.module_temperature_packets = {
            "7E61": (39.0, "°C"),
            "7113": (40.0, "°C"),
        }
        await telemetry.async_refresh()
        await hass.async_block_till_done()
        for projection in (entity, alias.entity_id):
            state = hass.states.get(projection)
            assert state.state == "unknown", (projection, state.state, state.attributes)
            assert state.attributes["Measurement status"] == (
                "equivalent_source_unavailable"
            )
        Peer.module_temperature_packets.pop("7E61")
        await telemetry.async_refresh()
        await hass.async_block_till_done()
        observed = hass.states.get(entity).attributes["observed_at"]
        assert observed
        for projection in (entity, alias.entity_id):
            state = hass.states.get(projection)
            assert float(state.state) == 40
            assert state.attributes["source"] == "http"
            assert state.attributes["observed_at"] == observed
        before = Peer.module_temperature_reads
        Peer.module_temperature_packets.clear()
        Peer.em_present = False
        await telemetry.async_refresh()
        await relay.async_refresh()
        assert Peer.module_temperature_reads == before
        for projection in (entity, alias.entity_id):
            state = hass.states.get(projection)
            assert float(state.state) == 40, (projection, state.state, state.attributes)
            assert state.attributes["freshness"] == "stale_last_known"
            assert state.attributes["observed_at"] == observed
        Peer.em_present = True
        Peer.module_temperature_packets = {"7113": (40.0, "°C")}
        await telemetry.async_refresh()
        await hass.async_block_till_done()
        assert (
            registry.async_get_entity_id(
                "sensor", "deltasol", f"isolated-gateway_{direct}"
            )
            == entity
        )
        assert float(hass.states.get(entity).state) == 40
        await await_native_control_recovery(relay, expected)
        Peer.module_temperature_packets.clear()
        # Capture evidence comes from actual read-only wire observations on
        # the independent peer, not an injected decoded sensor state.
        capture = runtime.capture
        assert capture.status == "complete"
        selected = Peer.settings[60]
        assert selected in (0, 1)
        suffix = "C" if selected == 0 else "F"
        names = {
            "TemperatureHysteresisSelector": 60,
            "Sensor_Regler_S1_Wert_C": 225,
            "Sensor_Regler_S1_Wert": 224,
            "Sensor_Regler_S1_MinimumWert": 231,
            f"Sensor_Regler_S1_MinimumWert_{suffix}": 232 + selected,
        }
        live_raw = 430 if selected == 0 else 1094
        min_raw = 150 if selected == 0 else 590
        with (
            patch.dict(
                Peer.extra_lookups,
                {
                    semantic_hash(name): index
                    for name, index in names.items()
                    if index != 225
                },
            ),
            patch.object(Peer, "temperature_parent_vbus", live_raw),
            patch.dict(Peer.extra_values, {231: min_raw, 232 + selected: min_raw}),
        ):
            Peer.extra_lookups.pop(semantic_hash("Sensor_Regler_S1_Wert_C"), None)
            observed = await relay.async_read_configuration_batch(capture, names)
            assert observed["Sensor_Regler_S1_Wert_C"].status == "not_resolved"
            assert observed["Sensor_Regler_S1_Wert"].value == live_raw
            with patch.dict(capture.results, observed):
                before = Peer.temperature_parent_reads
                await relay.async_refresh()
                assert Peer.temperature_parent_reads == before
                Peer.temperature_missing = True
                await telemetry.async_refresh()
                assert SENSOR_UID not in telemetry.data
                # A P1/control or transport turn can defer the parent read.
                # Require the actual new parent observation, not one refresh.
                await await_measurement_read(
                    lambda: Peer.temperature_parent_reads,
                    before,
                    sensor,
                    43,
                    "unknown",
                    mapping="/224",
                )
                assert_same_native_entity()
                endpoint, _ = telemetry.telemetry_observations[SENSOR_UID]
                assert endpoint.parameter_mapping.endswith("/224")
                # Change the peer response only outside an admitted grant.
                # The invalid parent must be read and rejected, not merely
                # remain unobserved while displaying a previous good value.
                async with relay._lock:
                    before = Peer.temperature_parent_reads
                    Peer.temperature_parent_vbus = 8888
                await await_measurement_read(
                    lambda: Peer.temperature_parent_reads,
                    before,
                    sensor,
                    43,
                    "stale_last_known",
                    mapping="/224",
                )
                assert_same_native_entity()
                Peer.temperature_parent_vbus = live_raw
                Peer.deny_http_data = True
                await telemetry.async_refresh()
                await relay.async_refresh()
                assert not relay.last_update_success
                assert float(hass.states.get(sensor).state) == 43
                Peer.deny_http_data = False
                Peer.temperature_missing = False
                await telemetry.async_refresh()
                assert float(hass.states.get(sensor).state) == 42
                assert hass.states.get(sensor).attributes["source"] == "http"
        await await_native_control_recovery(relay)
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        print("NATIVE_CONTRACT DS-REL/PAR temperature fallback PASS", flush=True)
    finally:
        Peer.temperature = original_temperature
        Peer.temperature_missing = False
        Peer.temperature_refused = False
        Peer.packet_timestamp = None
        Peer.snapshot_timestamp = None
        Peer.deny_http = False
        Peer.deny_http_data = False
        Peer.extra_lookups.pop(semantic_hash("Sensor_Regler_S1_Wert_C"), None)
        Peer.extra_lookups.pop(semantic_hash("Sensor_Modul1_S1_Wert_C"), None)
        Peer.module_temperature_packets.clear()
        Peer.em_present = True


async def keep_connected_lifecycle(
    hass, entry, registry, *, exercise_overlap=False, comparison_only=False
):
    """Exercise both transport modes on the same installed native controls."""
    relay = vbus_owner(entry.runtime_data)
    controls = dict(relay.data.configuration)
    assert controls and not entry.options.get("keep_connected", False)
    comparison_probe_name = (
        next(
            cap.setting.name
            for cap in controls.values()
            if cap.setting.name == "Heizung_Heizkreis1_Raumthermostat1_Aktiviert"
        )
        if comparison_only
        else None
    )
    entity_ids = {
        uid: registry.async_get_entity_id(cap.setting.kind, "deltasol", uid)
        for uid, cap in controls.items()
    }
    assert all(entity_ids.values())
    capture = entry.runtime_data.capture
    capture_marker = (capture.started_at, capture.offset)
    options = dict(entry.options)
    flow = hass.config_entries.options
    if not comparison_only:
        with patch.object(
            type(relay.api), "dedicated_passive_stream", property(lambda _: True)
        ):
            # Isolate the presentation policy; the peer remains a legacy peer.
            dedicated_form = await flow.async_init(entry.entry_id)
            dedicated_schema = dedicated_form["data_schema"].schema
            assert "keep_connected" not in dedicated_schema
            assert "scan_interval" in dedicated_schema
            assert "vbus_maximum_load" in dedicated_schema
            assert {
                "vbus_operational_minimum_seconds",
                "static_refresh_seconds",
                "structural_refresh_seconds",
                "performance_recalibration_days",
                "http_packet_freshness_seconds",
            } <= {field.schema for field in dedicated_schema}
            assert ("vbus_command_only_test" in dedicated_schema) == bool(
                entry.options.get("show_engineering")
                or entry.options.get("vbus_command_only_test")
            )
            flow.async_abort(dedicated_form["flow_id"])

    def assert_parity(snapshot, *, live):
        current = snapshot.configuration if live else snapshot.known_settings
        missing = controls.keys() - current.keys()
        assert not missing, sorted(missing)
        for uid, cap in controls.items():
            assert current[uid].raw == cap.raw, uid
            entity_id = registry.async_get_entity_id(cap.setting.kind, "deltasol", uid)
            assert entity_id == entity_ids[uid], uid
            if live and registry.async_get(entity_id).disabled_by is None:
                state = hass.states.get(entity_id)
                assert state is not None, uid
                assert state.state not in ("unknown", "unavailable"), uid

    async def refresh_with_budget(owner, stage, *, request_name=None):
        before = owner.api.parameter_transport_health()
        started = time.monotonic()
        try:
            async with asyncio.timeout(90):
                if request_name is not None:
                    owner._pending_names.add(request_name)
                await owner.async_refresh()
                await await_native_control_recovery(owner, controls.keys())
                assert owner.last_update_success
        except TimeoutError as error:
            after = owner.api.parameter_transport_health()
            raise AssertionError(
                "Keep-connected lifecycle refresh exceeded its budget",
                {
                    "stage": stage,
                    "elapsed_seconds": time.monotonic() - started,
                    "grants": after["sessions"] - before["sessions"],
                    "tcp_connections": (
                        after["tcp_connections"] - before["tcp_connections"]
                    ),
                    "reused_connections": (
                        after["reused_connections"] - before["reused_connections"]
                    ),
                    "missing_controls": sorted(
                        controls.keys() - owner.data.configuration.keys()
                    ),
                    "selector_coverage": owner.data.selector_coverage,
                    "transport": after,
                },
            ) from error

    async def set_connection_mode(enabled):
        retiring = vbus_owner(entry.runtime_data)
        result = await flow.async_init(entry.entry_id)
        assert "keep_connected" in result["data_schema"].schema
        assert "vbus_maximum_load" in result["data_schema"].schema
        if exercise_overlap and enabled:
            # Reproduce the qualification race with a real observation while
            # the Options Flow is open. Do not assign a synthetic timestamp.
            uid = (
                "isolated-gateway_7112_"
                "Heizung_Heizkreis1_Raumthermostat1_Aktiviert_configuration"
            )
            assert uid in controls
            before = retiring.data.last_observation(uid)[1]
            await refresh_external_inventory(retiring, 13820)
            after = retiring.data.last_observation(uid)[1]
            assert before is not None and after is not None and after > before
            print("DEVELOPER_VBUS observation during Options Flow PASS", flush=True)

        restored_history = None
        renewed = {}
        notify = type(retiring).async_update_listeners

        def observe_publication(owner):
            nonlocal restored_history
            if owner is not retiring and owner.data is not None:
                if restored_history is None:
                    restored_history = owner.data
                for uid in controls.keys() & owner.data.configuration.keys():
                    renewed[uid] = owner.data.last_observation(uid)[1]
            notify(owner)

        # Observe the actual historical publication and subsequent verified
        # updates, rather than assuming no native poll can run during reload.
        with patch.object(
            type(retiring), "async_update_listeners", new=observe_publication
        ):
            visible = result["data_schema"].schema
            submitted = {key: value for key, value in options.items() if key in visible}
            # Exercise the actual non-default Options Flow on the same
            # installation; the following mode change restores the originals.
            if exercise_overlap and enabled and not comparison_only:
                submitted.update(
                    vbus_operational_minimum_seconds=30,
                    static_refresh_seconds=300,
                    structural_refresh_seconds=900,
                    performance_recalibration_days=14,
                    http_packet_freshness_seconds=60,
                )
            from homeassistant.helpers.selector import SelectSelector

            load = options.get("vbus_maximum_load", 0)
            submitted["vbus_maximum_load"] = (
                str(load)
                if isinstance(visible["vbus_maximum_load"], SelectSelector)
                else int(load)
            )
            result = await flow.async_configure(
                result["flow_id"], {**submitted, "keep_connected": enabled}
            )
            assert result["type"] == "create_entry"
            await hass.async_block_till_done()
            await await_parameter_start(entry)
            assert bool(entry.options["keep_connected"]) == enabled
            assert type(entry.options["vbus_maximum_load"]) is int
            assert entry.options["vbus_maximum_load"] == int(
                options.get("vbus_maximum_load", 0)
            )
            for key, expected in (
                ("vbus_operational_minimum_seconds", 0 if comparison_only else 15),
                ("static_refresh_seconds", 60),
                ("structural_refresh_seconds", 60 if comparison_only else 900),
                ("performance_recalibration_days", 7),
                ("http_packet_freshness_seconds", 0),
            ):
                assert entry.options.get(key, expected) == submitted.get(key, expected)
            # Comparative execution must also run against the exact released
            # predecessor, which does not implement these new preferences.
            # Candidate native lifecycle still requires every applied value.
            if not comparison_only:
                telemetry = entry.runtime_data.coordinator
                new_owner = vbus_owner(entry.runtime_data)
                assert new_owner.operational_minimum_seconds == submitted.get(
                    "vbus_operational_minimum_seconds", 15
                )
                assert (
                    new_owner.static_refresh_interval.total_seconds()
                    == submitted.get("static_refresh_seconds", 60)
                )
                assert (
                    new_owner.structural_refresh_interval.total_seconds()
                    == submitted.get("structural_refresh_seconds", 900)
                )
                assert telemetry.http_packet_freshness_seconds == submitted.get(
                    "http_packet_freshness_seconds", 0
                )
                assert telemetry.http_timing.recurrence.days == submitted.get(
                    "performance_recalibration_days", 7
                )
                assert (
                    entry.runtime_data.performance_test.recurrence.days
                    == submitted.get("performance_recalibration_days", 7)
                )
            assert entry.runtime_data.capture.status == "complete"
            restored = entry.runtime_data.capture
            assert (restored.started_at, restored.offset) == capture_marker
            await hass.async_block_till_done()

        relay = vbus_owner(entry.runtime_data)
        assert retiring.closing and relay is not retiring
        # The retiring owner can publish between opening Options Flow and
        # unload. Its final committed snapshot, not an earlier sample, is
        # the source of the persisted observations.
        previous = retiring.data
        assert restored_history is not None
        assert not restored_history.configuration and not restored_history.capabilities
        assert_parity(restored_history, live=False)
        for uid in controls:
            actual = restored_history.last_observation(uid)[1]
            expected = previous.last_observation(uid)[1]
            assert actual == expected, (uid, expected, actual)
        # Later reads may legitimately renew a property before another
        # observation invalidates it. Retained stamps must have published
        # live evidence or exactly match the restored historical observation.
        assert_parity(relay.data, live=False)
        for uid in controls.keys() - relay.data.configuration.keys():
            assert hass.states.get(entity_ids[uid]).state == "unavailable", uid
            actual = relay.data.last_observation(uid)[1]
            expected = renewed.get(uid, restored_history.last_observation(uid)[1])
            assert actual == expected, (uid, expected, actual)
        return relay

    async def retained_connection():
        # Observe the independently authenticated peer socket, not an
        # integration-private connection object. Allow its old handler to exit.
        async with asyncio.timeout(3):
            while len(Peer.active_connections) != 1:
                await asyncio.sleep(0.05)
        return next(iter(Peer.active_connections))

    async def await_closed(connection):
        async with asyncio.timeout(3):
            while connection in Peer.active_connections:
                await asyncio.sleep(0.05)

    # Exercise the explicit reconnect opt-out and independent readback.
    # Accelerate healthy grant pacing only; keep the actual socket lifecycle.
    # Production cadence is measured separately in scheduled_cadence.
    Peer.keep_connected = True
    try:
        with (
            qualification_capture_filter(),
            patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 0.05),
            patch("custom_components.deltasol.DISCOVERY_BATCH_GAP_SECONDS", 0.02),
        ):
            relay = await set_connection_mode(True)
            api = relay.api
            before = api.parameter_transport_health()
            sessions_before = Peer.sessions
            started = time.monotonic()
            await refresh_with_budget(
                relay,
                "retained connection comparison probe"
                if comparison_only
                else "retained connection initial inventory",
                request_name=comparison_probe_name,
            )
            after = api.parameter_transport_health()
            grants = after["sessions"] - before["sessions"]
            connections = after["tcp_connections"] - before["tcp_connections"]
            reused = after["reused_connections"] - before["reused_connections"]
            assert 0 <= connections < grants and reused > 0, {
                "configured_keep_connected": entry.options.get("keep_connected"),
                "transport_keep_connected": api._parameters.keep_connected,
                "fresh_grants": api._parameters.fresh_grants,
                "grants": grants,
                "tcp_connections": connections,
                "reused_connections": reused,
                "recent_sessions": [
                    {
                        key: row.get(key)
                        for key in (
                            "attempt_id",
                            "reused_connection",
                            "release_confirmation",
                            "success",
                            "failure",
                        )
                    }
                    for row in after.get("recent_sessions", ())[-max(grants, 1) :]
                ],
            }
            assert_parity(relay.data, live=True)
            print(
                f"ISOLATED_HA keep-connected refresh grants={grants} "
                f"tcp={connections} peer_tcp={Peer.sessions - sessions_before} "
                f"reused={reused} controls={len(relay.data.configuration)} "
                f"elapsed={time.monotonic() - started:.2f}s",
                flush=True,
            )

            if comparison_only:
                # The comparator needs equivalent read costs in each mode,
                # not another complete mutation/fault/reload journey. The
                # exact candidate's lifecycle below owns those assertions.
                retained_metrics = {
                    "grants": grants,
                    "connections": connections,
                    "reused": reused,
                }
                connection = await retained_connection()
                relay = await set_connection_mode(False)
                await await_closed(connection)
                assert not entry.options["keep_connected"]
                before = relay.api.parameter_transport_health()
                await refresh_with_budget(
                    relay,
                    "comparison reconnect probe",
                    request_name=comparison_probe_name,
                )
                after = relay.api.parameter_transport_health()
                assert_parity(relay.data, live=True)
                reconnect = {
                    "grants": after["sessions"] - before["sessions"],
                    "connections": after["tcp_connections"] - before["tcp_connections"],
                    "reused": after["reused_connections"]
                    - before["reused_connections"],
                }
                assert reconnect["grants"] > 0
                assert reconnect["connections"] == reconnect["grants"]
                assert reconnect["reused"] == 0
                return {"retained": retained_metrics, "reconnect": reconnect}

            # The TCP connection remains open while another independent client
            # takes and returns a bus grant. The peer locks grants, not sockets.
            from custom_components.deltasol.vbus import open_vbus

            def independent_read():
                with (
                    open_vbus("127.0.0.1", "local-test") as connection,
                    connection.bus(ADDRESS),
                ):
                    return connection.read(ADDRESS, 0)

            retained = await retained_connection()
            assert not Peer.owner.locked()
            assert await asyncio.to_thread(independent_read) == CHANGESET
            assert await retained_connection() == retained
            assert not Peer.owner.locked()

            # A healthy legacy retained connection stays open until a fault,
            # opt-out or unload (1.3.6 contract). Isolate the idle window from
            # scheduled reads without modifying the transport policy.
            from datetime import timedelta

            with patch.object(
                relay, "_next_refresh_interval", return_value=timedelta(seconds=20)
            ):
                make_relay_observations_due(relay)
                Peer.drop_relay_response = True
                await refresh_with_budget(relay, "retained fault recovery")
                assert not Peer.drop_relay_response
                recovered = api.parameter_transport_health()
                assert recovered["tcp_connections"] > after["tcp_connections"]
                await await_closed(retained)
                assert_parity(relay.data, live=True)
                await refresh_with_budget(relay, "post-recovery inventory")
                await hass.async_block_till_done()
                assert_parity(relay.data, live=True)
                retained = await retained_connection()
                idle_before = (Peer.sessions, Peer.grants)
                # Exceed the previous ten-second idle expiry. No bus grant
                # may be held or renewed merely to keep TCP connected.
                await asyncio.sleep(11)
                assert (Peer.sessions, Peer.grants) == idle_before
                assert Peer.active_connections == {retained}
                assert not Peer.owner.locked()

            for _ in range(2):
                make_relay_observations_due(relay)
                before = api.parameter_transport_health()
                peer_connections = Peer.sessions
                await refresh_with_budget(relay, "reuse after idle interval")
                after = api.parameter_transport_health()
                assert after["sessions"] > before["sessions"]
                assert after["tcp_connections"] == before["tcp_connections"]
                assert after["reused_connections"] > before["reused_connections"]
                assert Peer.sessions == peer_connections
                assert await retained_connection() == retained
                assert not Peer.owner.locked()
                assert_parity(relay.data, live=True)

            # Actual native persistent write and restoration, one save each.
            # The mutation may reuse TCP; post-save verification must use
            # a different, positively released read-only grant and fresh TCP.
            daylight = registry.async_get_entity_id(
                "switch",
                "deltasol",
                "isolated-gateway_7112_AutoSommerWinterzeit_configuration",
            )
            assert daylight
            original = Peer.settings[56]
            for wanted in (1 - original, original):
                before = api.parameter_transport_health()
                saves, grants = Peer.saves, Peer.grants
                await hass.services.async_call(
                    "switch",
                    "turn_on" if wanted else "turn_off",
                    {"entity_id": daylight},
                    blocking=True,
                )
                assert Peer.settings[56] == wanted and Peer.saves == saves + 1
                assert hass.states.get(daylight).state == ("on" if wanted else "off")
                after = api.parameter_transport_health()
                count = after["sessions"] - before["sessions"]
                assert count >= 2 and Peer.grants >= grants + 2
                rows = after["recent_sessions"][-count:]
                mutation = [
                    pos for pos, row in enumerate(rows) if row["mutation_requests"]
                ]
                assert len(mutation) == 1, rows
                pos = mutation[0]
                assert pos + 1 < len(rows), rows
                write, readback = rows[pos : pos + 2]
                for row in (write, readback):
                    assert row["success"] and row["release_confirmation"] in (
                        "controller_offer",
                        "controller_live_packet",
                    ), rows
                assert readback["mutation_requests"] == 0, rows
                assert readback["read_requests"] > 0, rows
                assert not readback["reused_connection"], rows
                assert after["tcp_connections"] > before["tcp_connections"]

            # A fresh snapshot can make ordinary polling a no-op. Require
            # an actual read grant before testing retained-socket lifecycle.
            make_relay_observations_due(relay)
            before = api.parameter_transport_health()
            await refresh_with_budget(relay, "retained connection before unload")
            assert api.parameter_transport_health()["sessions"] > before["sessions"]
            retained = await retained_connection()
            relay = await set_connection_mode(False)
            await await_closed(retained)
            assert not entry.options["keep_connected"]
            before = relay.api.parameter_transport_health()
            await refresh_with_budget(relay, "reconnect mode initial inventory")
            await hass.async_block_till_done()
            assert_parity(relay.data, live=True)
            after = relay.api.parameter_transport_health()
            grants = after["sessions"] - before["sessions"]
            connections = after["tcp_connections"] - before["tcp_connections"]
            assert grants > 0 and connections == grants
            assert after["reused_connections"] == before["reused_connections"]
            print(
                f"ISOLATED_HA reconnect refresh grants={grants} tcp={connections} "
                f"controls={len(relay.data.configuration)}",
                flush=True,
            )
            print("DEVELOPER_VBUS keep-connected lifecycle PASS", flush=True)
    finally:
        Peer.keep_connected = False


async def rejected_authentication_action(hass, entry, select, sensor):
    """Exercise a real rejected command competing with an older read plan."""
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.deltasol.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    relay = vbus_owner(entry.runtime_data)
    api = relay.api
    original = api.set_relay_mode
    previous = hass.states.get(select).state
    assert previous != "unavailable"
    writes, saves = Peer.writes, Peer.saves
    denials = Peer.authentication_denials
    armed = False

    def deny_action(*args, **kwargs):
        nonlocal armed
        armed = True
        Peer.deny = True
        return original(*args, **kwargs)

    # The old refresh must genuinely have an outstanding VBus grant.
    relay.invalidate_inventory_refresh()
    Peer.offer_waiting.clear()
    Peer.offer_release.clear()
    Peer.hold_next_offer = True
    refresh = asyncio.create_task(relay.async_refresh())
    with patch.object(api, "set_relay_mode", new=deny_action):
        try:
            assert await asyncio.to_thread(Peer.offer_waiting.wait, 10)
            action = asyncio.create_task(
                hass.services.async_call(
                    "select",
                    "select_option",
                    {"entity_id": select, "option": "Off"},
                    blocking=True,
                )
            )
            await asyncio.sleep(0.1)
            assert not action.done()
        finally:
            Peer.offer_release.set()
        try:
            await action
        except HomeAssistantError as error:
            assert "credentials" in str(error), str(error)
        else:
            raise AssertionError("Authentication failure accepted")
        await refresh
    assert armed and Peer.authentication_denials > denials
    assert (Peer.writes, Peer.saves) == (writes, saves)
    assert hass.states.get(select).state == "unavailable"
    assert float(hass.states.get(sensor).state) == 42
    access = (await async_get_config_entry_diagnostics(hass, entry))["parameter_access"]
    assert access["status"] == "unavailable", access
    assert access["last_error"] == "authentication", access
    assert access["relays"]["R4"]["mode"] is None
    assert access["relays"]["R4"]["last_observed_mode"] == previous
    assert access["relays"]["R4"]["writable_options"] == []
    print("DEVELOPER_VBUS concurrent authentication rejection PASS", flush=True)


class InventoryRefreshTimeout(AssertionError):
    """Retain measured deadline failure, distinct from other assertions."""


def inventory_refresh_pending(relay, *, include_controls=False):
    """Use the production inventory boundary, retaining predecessor support."""
    snapshot = relay.data
    rotation = getattr(snapshot, "inventory_rotation_pending", None)
    return bool(
        relay._last_full_attempt is None
        or snapshot.inventory_cursor is not None
        or getattr(snapshot, "inventory_pending", None) is not None
        or snapshot.selector_coverage["pending"] > 0
        or snapshot.cached_selectors
        or snapshot.hardware_pending
        or (
            rotation is not None
            and rotation(getattr(relay, "_hardware_refresh_after", None))
        )
        or (
            include_controls
            and (
                relay._control_recovery
                or relay._pending_relay_recovery
                or relay._pending_names
                or relay._pending_weekly_owners
            )
        )
    )


async def refresh_external_inventory(
    relay, *changed_indices, continue_inventory=False, include_dependents=True
):
    """Observe real fixture changes through the existing scoped read owner.

    Without indices, keep the full discovery scenario unless explicitly
    draining an existing post-action inventory. Indexed calls exercise native
    semantics with explicit read demand, not autonomous change detection.
    Excluding dependents isolates selector evidence from subsequent read debt.
    """
    assert not (changed_indices and continue_inventory)
    before = Peer.sessions
    if changed_indices:
        snapshot = relay.data
        matches = {
            (name, index)
            for setting in (
                *snapshot.profile.settings,
                *(cap.setting for cap in snapshot.known_settings.values()),
            )
            for name, index in setting.expected.items()
            if index in changed_indices
        }
        assert {index for _, index in matches} == set(changed_indices), changed_indices
        changed = {name for name, _ in matches}
        dependents, _, owners = snapshot.affected_configuration(*changed)
        names = changed | dependents if include_dependents else changed
        relay._pending_names.update(names)
        if include_dependents:
            relay._pending_weekly_owners.update(owners)
    elif not continue_inventory:
        relay.invalidate_inventory_refresh()
    # Full discovery is bounded independently of scoped recovery. Keep
    # every completion predicate and measure real cost, not the watchdog.
    started = time.monotonic()
    initial_health = relay.api.parameter_transport_health() or {}
    session_cursor = max(
        (
            row.get("attempt_id", 0)
            for row in initial_health.get("recent_sessions", ())
            if type(row.get("attempt_id")) is int
        ),
        default=0,
    )
    receipt_gaps = 0
    service_ledger = {}
    load_wait_samples = 0
    maximum_load_wait = 0.0
    cooldown_wait_samples = 0
    maximum_cooldown_wait = 0.0
    last_progress = started
    task_trace = None

    def record_service():
        nonlocal session_cursor, receipt_gaps
        health = relay.api.parameter_transport_health() or {}
        sessions = sorted(
            (
                row
                for row in health.get("recent_sessions", ())
                if type(row.get("attempt_id")) is int
                and row["attempt_id"] > session_cursor
            ),
            key=lambda row: row["attempt_id"],
        )
        for session in sessions:
            attempt_id = session["attempt_id"]
            if attempt_id > session_cursor + 1:
                receipt_gaps += attempt_id - session_cursor - 1
            session_cursor = attempt_id
            record_priority_service(service_ledger, session)
        summary = priority_service_summary(service_ledger, receipt_gaps)
        for stats in summary["by_priority"].values():
            stats["distinct_plan_identities"] = len(stats.pop("plan_identities"))
            stats.pop("repeated_plan_identities")
        return summary

    def trace_progress():
        snapshot = relay.data
        health = relay.api.parameter_transport_health() or {}
        return {
            "elapsed_seconds": round(time.monotonic() - started, 1),
            "last_update_success": relay.last_update_success,
            "coordinator_lock_locked": relay._lock.locked(),
            "peer_owner_locked": Peer.owner.locked(),
            "cached_selector_count": len(snapshot.cached_selectors),
            "cached_selectors": sorted(snapshot.cached_selectors)[:12],
            "inventory_cursor": snapshot.inventory_cursor,
            "inventory_pending_name_count": len(
                (snapshot.inventory_pending or ((), None))[0]
            ),
            "inventory_rotation_pending": snapshot.inventory_rotation_pending(
                getattr(relay, "_hardware_refresh_after", None)
            ),
            "fair_cycle": {
                "phase": relay._grant_cycle.phase,
                "positions": relay._grant_cycle.positions,
                "shared_wait": repr(relay._grant_cycle.shared_wait),
            },
            "load_wait_seconds": relay.api.parameter_load_wait(),
            "cooldown_seconds": relay.api.parameter_cooldown_remaining(),
            "transport": {
                key: health.get(key)
                for key in (
                    "sessions",
                    "physical_grants",
                    "physical_recovery_pending",
                    "consecutive_transport_failures",
                    "last_failure",
                )
            },
        }

    def inventory_state(snapshot):
        parameters = sys.modules.get("custom_components.deltasol.parameters")
        profile = getattr(snapshot, "profile", None)
        refresh_after = getattr(snapshot, "hardware_refresh_after", None)
        cached = getattr(snapshot, "cached_hardware", ())
        due = getattr(parameters, "hardware_roles_due", None)
        output_registry = getattr(profile, "native_output_registry", None)
        outputs = output_registry() if callable(output_registry) else {}
        input_layout = getattr(snapshot, "input_layout", {})
        rotation = getattr(snapshot, "inventory_rotation_pending", None)
        selector_plan = getattr(snapshot, "selector_plan", None)
        selector_hints = getattr(snapshot, "selector_hints", {})
        selector_times = getattr(snapshot, "selector_observation_times", {})
        cached_selectors = getattr(snapshot, "cached_selectors", ()) or ()
        boundary = getattr(relay, "_hardware_refresh_after", None)
        structural = getattr(selector_plan, "structural", ()) or ()
        structural_pending = [
            {
                "name": name,
                "index": index,
                "status": getattr(selector_hints.get(name), "status", None),
                "observed_at": repr(selector_times.get(name)),
                "cached": name in cached_selectors,
            }
            for name, index in structural
            if (
                name not in selector_hints
                or name in cached_selectors
                or selector_times.get(name) is None
                or (boundary is not None and selector_times[name] < boundary)
            )
        ]
        pending_inventory = getattr(snapshot, "inventory_pending", None)
        pending_names = pending_inventory[0] if pending_inventory is not None else ()
        input_names = (name for name, row in input_layout.items() if row[4] is not None)
        module_flags = getattr(snapshot, "module_flags", {})
        pending_modules = getattr(snapshot, "pending_module_registry", None)
        attempted = getattr(snapshot, "inventory_attempted", ())

        def due_names(names, observations, kind):
            if not callable(due):
                return None
            return sorted(due(names, observations, cached, kind, refresh_after))

        module_rows = (
            {
                slot: {
                    "missing": sorted(
                        name
                        for name, _ in flags
                        if name not in module_flags.get(slot, {})
                    ),
                    "observed": sorted(module_flags.get(slot, {})),
                }
                for slot, flags in pending_modules.items()
            }
            if isinstance(pending_modules, dict)
            else None
        )
        return {
            "hardware_refresh_after": (
                refresh_after.isoformat()
                if hasattr(refresh_after, "isoformat")
                else repr(refresh_after)
            ),
            "coordinator_hardware_refresh_after": repr(
                getattr(relay, "_hardware_refresh_after", None)
            ),
            "input_catalog_status": getattr(snapshot, "input_catalog_status", None),
            "cached_hardware_count": len(cached),
            "cached_hardware_sample": sorted(cached)[:12],
            "pending_module_slots": (
                sorted(pending_modules) if isinstance(pending_modules, dict) else None
            ),
            "pending_module_rows": module_rows,
            "pending_module_flag_times": (
                {
                    slot: repr(getattr(snapshot, "module_flag_times", {}).get(slot))
                    for slot in pending_modules
                }
                if isinstance(pending_modules, dict)
                else None
            ),
            "output_role_count": len(getattr(snapshot, "output_roles", {})),
            "output_roles_due": due_names(
                outputs,
                getattr(snapshot, "output_roles", {}),
                "output",
            ),
            "input_role_count": len(getattr(snapshot, "input_roles", {})),
            "input_roles_due": due_names(
                input_names,
                getattr(snapshot, "input_roles", {}),
                "input",
            ),
            "hardware_pending": getattr(snapshot, "hardware_pending", None),
            "inventory_rotation_pending": (
                rotation(boundary) if callable(rotation) else None
            ),
            "inventory_pending_checkpoint_present": pending_inventory is not None,
            "inventory_pending_name_count": len(pending_names),
            "structural_selector_count": len(structural),
            "structural_renewal_pending": (
                snapshot.structural_renewal_pending(boundary)
                if callable(getattr(snapshot, "structural_renewal_pending", None))
                else None
            ),
            "structural_renewal_pending_count": len(structural_pending),
            "structural_renewal_pending_sample": structural_pending[:12],
            "inventory_attempted_count": len(attempted),
            "inventory_attempted_sample": sorted(attempted)[:12],
            "incomplete": getattr(snapshot, "incomplete", None),
            "failed_object_count": len(getattr(snapshot, "failed_objects", ())),
        }

    try:
        async with asyncio.timeout(90 if changed_indices else 240):
            # Start the cohort once; the existing coordinator owns all
            # serialized continuations after each physical receipt.
            await relay.async_refresh()
            while True:
                ledger = record_service()
                load_wait = relay.api.parameter_load_wait()
                cooldown_wait = relay.api.parameter_cooldown_remaining()
                maximum_load_wait = max(maximum_load_wait, load_wait)
                maximum_cooldown_wait = max(maximum_cooldown_wait, cooldown_wait)
                load_wait_samples += load_wait > 0
                cooldown_wait_samples += cooldown_wait > 0
                if not relay.last_update_success:
                    last_exception = getattr(relay, "last_exception", None)
                    health = relay.api.parameter_transport_health() or {}
                    recent_sessions = list(health.get("recent_sessions", ()))
                    raise AssertionError(
                        "Coordinator update failed during inventory refresh",
                        {
                            "last_exception": repr(last_exception),
                            "last_exception_traceback": (
                                "".join(traceback.format_exception(last_exception))
                                if last_exception is not None
                                else None
                            ),
                            "last_update_time": repr(
                                getattr(relay, "last_update_time", None)
                            ),
                            "transport": {
                                key: health.get(key)
                                for key in (
                                    "sessions",
                                    "last_failure",
                                    "consecutive_transport_failures",
                                    "release_recoveries",
                                    "release_unconfirmed_sessions",
                                    "physical_recovery_pending",
                                    "cooldown_seconds",
                                )
                            },
                            "recent_sessions": [
                                {
                                    key: row.get(key)
                                    for key in (
                                        "attempt_id",
                                        "request_kind",
                                        "failure",
                                        "deferred",
                                        "physical_grants",
                                        "release_recovered",
                                        "base_priority",
                                        "effective_priority",
                                        "hard_reason",
                                    )
                                }
                                for row in recent_sessions[-3:]
                            ],
                            "selector_coverage": relay.data.selector_coverage,
                            "inventory_cursor": relay.data.inventory_cursor,
                            "hardware_pending": relay.data.hardware_pending,
                            "pending_names": sorted(relay._pending_names),
                            "cooldown_seconds": relay.api.parameter_cooldown_remaining(),
                            "load_wait_seconds": relay.api.parameter_load_wait(),
                        },
                    )
                if changed_indices:
                    pending = bool(
                        names & relay._pending_names
                        or owners & relay._pending_weekly_owners
                    )
                else:
                    pending = inventory_refresh_pending(
                        relay, include_controls=continue_inventory
                    )
                if not pending:
                    break
                await asyncio.sleep(0.1)
                now = time.monotonic()
                if now - last_progress >= 15:
                    snapshot = relay.data
                    if (
                        continue_inventory
                        and task_trace is None
                        and now - started >= 150
                    ):
                        faulthandler.dump_traceback_later(
                            45, repeat=True, file=sys.stderr
                        )
                        task_trace = asyncio.create_task(
                            trace_asyncio_tasks(
                                "NATIVE_INVENTORY_ASYNC_TASKS",
                                progress=trace_progress,
                            )
                        )
                    print(
                        "NATIVE_INVENTORY_REFRESH_PROGRESS "
                        + json.dumps(
                            {
                                "elapsed_seconds": round(now - started, 1),
                                "sessions_since_request": Peer.sessions - before,
                                "selectors": dict(snapshot.selector_coverage),
                                "inventory_cursor": snapshot.inventory_cursor,
                                "inventory_pending": (
                                    len(snapshot.inventory_pending[0])
                                    if snapshot.inventory_pending is not None
                                    else 0
                                ),
                                "inventory_state": inventory_state(snapshot),
                                "service_ledger": ledger,
                                "unobserved_attempt_gaps": receipt_gaps,
                                "unattributed_elapsed_seconds": round(
                                    now
                                    - started
                                    - sum(
                                        stats["session_seconds"]
                                        for stats in ledger["by_priority"].values()
                                    ),
                                    3,
                                ),
                                "load_wait_remaining_seconds": load_wait,
                                "load_wait_samples": load_wait_samples,
                                "cooldown_remaining_seconds": cooldown_wait,
                                "cooldown_wait_samples": cooldown_wait_samples,
                                "maximum_load_wait_remaining_seconds": round(
                                    maximum_load_wait, 3
                                ),
                                "maximum_cooldown_remaining_seconds": round(
                                    maximum_cooldown_wait, 3
                                ),
                            },
                            sort_keys=True,
                        ),
                        flush=True,
                    )
                    last_progress = now
    except TimeoutError as error:
        snapshot = relay.data
        ledger = record_service()
        pending_control_details = []
        if changed_indices:
            for name in sorted(set(names) & relay._pending_names):
                known = [
                    (uid, cap)
                    for uid, cap in snapshot.known_settings.items()
                    if cap.setting.name == name
                ]
                live = [
                    (uid, cap)
                    for uid, cap in snapshot.configuration.items()
                    if cap.setting.name == name
                ]
                pending_control_details.append(
                    {
                        "name": name,
                        "property_reason": snapshot.property_reasons.get(name),
                        "retry_count": snapshot.retry_counts.get(name, 0),
                        "suspended": snapshot.discovery_suspended(name),
                        "known": [
                            {
                                "index": cap.setting.index,
                                "dependency_context": cap.dependency_context,
                                "observation_at": repr(
                                    snapshot.last_observation(uid)[1]
                                ),
                            }
                            for uid, cap in known
                        ],
                        "live": [
                            {
                                "index": cap.setting.index,
                                "current_binding": snapshot.current_read_binding(
                                    uid, cap
                                ),
                                "observation_at": repr(
                                    snapshot.last_observation(uid)[1]
                                ),
                            }
                            for uid, cap in live
                        ],
                    }
                )
        pending_inventory = (
            snapshot.inventory_pending[0]
            if snapshot.inventory_pending is not None
            else ()
        )
        pending_inventory_details = []
        if pending_inventory and snapshot.profile is not None:
            from custom_components.deltasol.parameters import (
                scheduled_setting_names,
            )

            inventory = relay.telemetry.observed_inventory
            catalog = relay._configuration_catalog()
            contracts = tuple(
                snapshot.profile.settings_for(snapshot.changeset, catalog)
            )
            hints = {
                **relay._configuration_hints(),
                **snapshot.selector_hints,
            }
            scheduled = scheduled_setting_names(contracts, hints)
            inventory_addresses = {device.address for device in inventory}

            def observation_state(name, index):
                row = hints.get(name)
                return {
                    "name": name,
                    "expected_index": index,
                    "observed_index": getattr(row, "index", None),
                    "status": getattr(row, "status", "pending"),
                }

            for name in sorted(pending_inventory):
                known = [
                    capability
                    for capability in snapshot.known_settings.values()
                    if capability.setting.name == name
                ]
                candidates = [setting for setting in contracts if setting.name == name]
                pending_inventory_details.append(
                    {
                        "name": name,
                        "scheduled": name in scheduled,
                        "live": any(
                            capability.setting.name == name
                            for capability in snapshot.configuration.values()
                        ),
                        "property_reason": snapshot.property_reasons.get(name),
                        "retry_count": snapshot.retry_counts.get(name, 0),
                        "suspended": snapshot.discovery_suspended(name),
                        "known": [
                            {
                                "index": capability.setting.index,
                                "owner_address": capability.device.address,
                                "owner_present": capability.device.address
                                in inventory_addresses,
                                "observation_contract": repr(
                                    capability.setting.observation_contract
                                ),
                            }
                            for capability in known
                        ],
                        "current_candidates": [
                            {
                                "index": setting.index,
                                "owner_address": setting.owner_address,
                                "observation_contract": repr(
                                    setting.observation_contract
                                ),
                                "dependencies": [
                                    observation_state(dependency, index)
                                    for dependency, index in (
                                        setting.reference_observation_layout().items()
                                    )
                                    if dependency != name
                                ],
                            }
                            for setting in candidates
                        ],
                    }
                )
        ordinary_requests = (
            relay._ordinary_requests_for_interval(
                snapshot,
                interval=relay._operational_refresh_interval(),
                lead=relay._operational_refresh_lead(),
                persist_targets=False,
            )
            if snapshot is not None
            else {}
        )
        ordinary_kind = (
            relay._grant_cycle.preview(
                ordinary_requests,
                current_wait=lambda kind: relay._ordinary_wait_members(
                    snapshot, ordinary_requests, kind
                ),
            )
            if snapshot is not None
            else None
        )
        pending_categories = Counter(
            "inactive"
            if detail["property_reason"] == "inactive"
            else "known_live"
            if any(row["current_binding"] for row in detail["live"])
            else "known_unbound"
            if detail["known"]
            else "unobserved"
            for detail in pending_control_details
        )
        dependency_service = ledger["by_priority"].get("P0/P0", {})
        print(
            "NATIVE_SCOPED_RECOVERY_TIMEOUT "
            + json.dumps(
                {
                    "changed_indices": changed_indices,
                    "elapsed_seconds": round(time.monotonic() - started, 1),
                    "pending_count": len(pending_control_details),
                    "pending_categories": dict(sorted(pending_categories.items())),
                    "pending_sample": [
                        {
                            "name": detail["name"],
                            "reason": detail["property_reason"],
                            "known": bool(detail["known"]),
                            "live": bool(detail["live"]),
                            "current_binding": any(
                                row["current_binding"] for row in detail["live"]
                            ),
                            "retry_count": detail["retry_count"],
                            "suspended": detail["suspended"],
                        }
                        for detail in pending_control_details[:40]
                    ],
                    "selectors": snapshot.selector_coverage,
                    "dependency_grants": dependency_service.get(
                        "hard_grants_by_reason", {}
                    ).get("dependency", 0),
                    "semantic_receipt_missing": dependency_service.get(
                        "semantic_receipt_missing", 0
                    ),
                },
                sort_keys=True,
            ),
            flush=True,
        )
        rotation = getattr(snapshot, "inventory_rotation_pending", None)
        raise InventoryRefreshTimeout(
            "Inventory refresh timed out",
            {
                "changed_indices": changed_indices,
                "continue_inventory": continue_inventory,
                "elapsed_seconds": time.monotonic() - started,
                "sessions_since_request": Peer.sessions - before,
                "live_controls": len(snapshot.configuration),
                "known_controls": len(snapshot.known_settings),
                "inventory_cursor": snapshot.inventory_cursor,
                "inventory_pending": sorted(
                    (getattr(snapshot, "inventory_pending", None) or ((), None))[0]
                ),
                "inventory_pending_details": pending_inventory_details,
                "inventory_state": inventory_state(snapshot),
                "inventory_refresh_pending": inventory_refresh_pending(
                    relay, include_controls=continue_inventory
                ),
                "hardware_pending": getattr(snapshot, "hardware_pending", None),
                "inventory_rotation_pending": (
                    rotation(getattr(relay, "_hardware_refresh_after", None))
                    if callable(rotation)
                    else None
                ),
                "scheduler": {
                    "selected_ordinary_kind": ordinary_kind,
                    "hard_work_pending": relay.has_priority_control_work(),
                    "ordinary_requests": {
                        kind: {
                            "name_count": len(scope.names),
                            "names": sorted(scope.names)[:8],
                            "owner_count": len(scope.owners),
                            "owners": sorted(scope.owners)[:8],
                            "object_count": len(scope.objects),
                            "objects": [
                                repr(item)
                                for item in sorted(scope.objects, key=repr)[:8]
                            ],
                            "relays": scope.relays,
                            "recovery_relay_count": len(scope.recovery_relays),
                            "recovery_relays": sorted(scope.recovery_relays)[:8],
                            "rotate_inventory": scope.rotate_inventory,
                            "hardware_only": scope.hardware_only,
                        }
                        for kind, scope in ordinary_requests.items()
                    },
                },
                "selectors": snapshot.selector_coverage,
                "failed_objects": snapshot.failed_objects,
                "pending_names": sorted(relay._pending_names),
                "pending_scoped_names": sorted(set(names) & relay._pending_names)
                if changed_indices
                else [],
                "pending_control_details": pending_control_details,
                "pending_weekly_owners": sorted(relay._pending_weekly_owners),
                "last_full_attempt": relay._last_full_attempt,
                "cooldown_seconds": relay.api.parameter_cooldown_remaining(),
                "load_wait_seconds": getattr(
                    relay.api, "parameter_load_wait", lambda: None
                )(),
                "timing": getattr(relay.api, "parameter_timing", dict)(),
                "transport": relay.api.parameter_transport_health(),
                "service_ledger": ledger,
                "unobserved_attempt_gaps": receipt_gaps,
                "unattributed_elapsed_seconds": round(
                    time.monotonic()
                    - started
                    - sum(
                        stats["session_seconds"]
                        for stats in ledger["by_priority"].values()
                    ),
                    3,
                ),
                "load_wait_samples": load_wait_samples,
                "maximum_load_wait_remaining_seconds": round(maximum_load_wait, 3),
                "cooldown_wait_samples": cooldown_wait_samples,
                "maximum_cooldown_remaining_seconds": round(maximum_cooldown_wait, 3),
            },
        ) from error
    finally:
        if task_trace is not None:
            task_trace.cancel()
            await asyncio.gather(task_trace, return_exceptions=True)
            faulthandler.cancel_dump_traceback_later()
    if not continue_inventory:
        assert Peer.sessions > before, "Expected a real VBus inventory observation"
    kind = (
        "scoped"
        if changed_indices
        else "continuation"
        if continue_inventory
        else "full"
    )
    print(
        f"NATIVE_INVENTORY {kind} "
        f"elapsed={time.monotonic() - started:.3f}s "
        f"grants={Peer.sessions - before} controls={len(relay.data.configuration)} "
        f"selectors={relay.data.selector_coverage} "
        f"service={json.dumps(record_service(), sort_keys=True)} "
        f"unobserved_attempt_gaps={receipt_gaps}",
        flush=True,
    )


def overdue_inventory(relay):
    """Age the fixture against its actual configured structural interval."""
    return time.monotonic() - relay.structural_refresh_interval.total_seconds() - 1


def make_relay_observations_due(relay):
    """Age fixture observations so a fault injection exercises a real read."""
    from dataclasses import replace
    from datetime import UTC, datetime, timedelta

    from custom_components import deltasol

    snapshot = relay.data
    assert snapshot.capabilities
    interval = (
        relay._operational_refresh_interval()
        if hasattr(relay, "_operational_refresh_interval")
        else getattr(deltasol, "OPERATIONAL_REFRESH_INTERVAL", timedelta(seconds=5))
    )
    stamp = datetime.now(UTC) - interval - timedelta(seconds=5)
    relay.data = replace(
        snapshot,
        observation_times={
            **snapshot.observation_times,
            **dict.fromkeys(snapshot.capabilities, stamp),
        },
    )


async def await_relay_response_fault(relay, fault, *, expected_resync=None):
    """Require the actual target request, then observe normal recovery."""
    assert fault in ("silence_relay_response", "drop_relay_response")
    assert not getattr(Peer, fault)
    make_relay_observations_due(relay)
    setattr(Peer, fault, True)
    await relay.async_refresh()
    async with asyncio.timeout(90):
        while getattr(Peer, fault) or (
            expected_resync is not None
            and relay.api.parameter_transport_health()["read_resync_successes"]
            < expected_resync
        ):
            # A queued settings/restoration turn can precede the due relay.
            # Do not fake the target observation or force an extra grant.
            await asyncio.sleep(0.1)
        await await_native_control_recovery(relay)
    assert not getattr(Peer, fault)
    if expected_resync is not None:
        assert relay.api.parameter_transport_health()["read_resync_successes"] == (
            expected_resync
        )
    print(f"NATIVE_CONTRACT actual target relay fault {fault} consumed", flush=True)


async def trace_asyncio_tasks(label, interval=15, progress=None):
    """Report pending coroutine locations while a native wait is stalled."""
    current = asyncio.current_task()
    while True:
        await asyncio.sleep(interval)
        tasks = []
        for task in sorted(asyncio.all_tasks(), key=lambda item: item.get_name()):
            if task is current or task.done():
                continue
            coroutine = task.get_coro()
            awaitable = coroutine
            await_chain = []
            for _ in range(16):
                frame = getattr(awaitable, "cr_frame", None) or getattr(
                    awaitable, "gi_frame", None
                )
                if frame is not None:
                    await_chain.append(f"{frame.f_code.co_name}:{frame.f_lineno}")
                awaited = getattr(awaitable, "cr_await", None) or getattr(
                    awaitable, "gi_yieldfrom", None
                )
                if awaited is None:
                    break
                awaitable = awaited
            await_chain.append(type(awaitable).__name__)
            tasks.append(
                {
                    "name": task.get_name(),
                    "coroutine": getattr(
                        coroutine, "__qualname__", type(coroutine).__name__
                    ),
                    "await_chain": await_chain,
                    "stack": [
                        f"{frame.f_code.co_name}:{frame.f_lineno}"
                        for frame in task.get_stack(limit=4)
                    ],
                }
            )
        report = {"count": len(tasks), "tasks": tasks[:80]}
        if progress is not None:
            report["progress"] = progress()
        print(label + " " + json.dumps(report), flush=True)


async def await_native_control_recovery(
    relay, expected=(), *, timeout=90, require_idle=False, observed_after=None
):
    """Observe autonomous HA polling; do not trigger recovery from the test."""
    # The exact predecessor and candidate must regain the same positive
    # native capability set before the shared lifecycle continues.
    expected = set(expected)
    if observed_after is not None and not expected:
        raise ValueError("An exact observation boundary requires expected members")
    started = time.monotonic()
    last_progress = started
    last_service_sample = started
    peer_before = (Peer.grants, Peer.reads, Peer.lookups)
    api = getattr(relay, "api", None)

    def transport_health():
        getter = getattr(api, "parameter_transport_health", None)
        return getter() or {} if getter is not None else {}

    def admission_wait(method):
        getter = getattr(api, method, None)
        return getter() if getter is not None else None

    initial_sessions = transport_health()
    session_floor = max(
        (
            row.get("attempt_id", 0)
            for row in initial_sessions.get("recent_sessions", ())
            if type(row.get("attempt_id")) is int
        ),
        default=0,
    )
    seen_sessions = set()
    service_ledger = {}
    semantic_members = {}
    trace = Peer.cadence_trace
    owns_trace = trace is None
    if owns_trace:
        trace = []
        Peer.cadence_trace = trace
    listener_publication = {"calls": 0, "seconds": 0.0, "maximum_seconds": 0.0}
    sensor_module = sys.modules.get("custom_components.deltasol.sensor")
    original_discovery_summary = getattr(
        sensor_module, "controller_discovery_summary", None
    )
    discovery_profiled = False

    def profile_discovery_summary(*args, **kwargs):
        nonlocal discovery_profiled
        runtime = args[0] if args else kwargs.get("runtime")
        owner = getattr(runtime, "vbus_coordinator", None)
        snapshot = getattr(owner, "data", None)
        if discovery_profiled or len(getattr(snapshot, "configuration", ())) < 100:
            return original_discovery_summary(*args, **kwargs)
        profiler = cProfile.Profile()
        profiler.enable()
        try:
            return original_discovery_summary(*args, **kwargs)
        finally:
            profiler.disable()
            discovery_profiled = True
            output = io.StringIO()
            pstats.Stats(profiler, stream=output).sort_stats("cumulative").print_stats(
                25
            )
            print(
                "NATIVE_DISCOVERY_PROJECTION_PROFILE "
                + json.dumps(
                    {
                        "configuration_count": len(snapshot.configuration),
                        "profile": output.getvalue(),
                    }
                ),
                flush=True,
            )

    if callable(original_discovery_summary):
        sensor_module.controller_discovery_summary = profile_discovery_summary
    settings_plan_timing = {
        "available": False,
        "reason": "runtime_plan_identity_unavailable",
        "calls": 0,
        "seconds": 0.0,
        "maximum_seconds": 0.0,
    }
    latest_ordinary_request = {}
    original_ordinary_requests = getattr(relay, "_ordinary_requests", None)
    request_patch = None
    if callable(original_ordinary_requests):

        def observe_ordinary_requests(snapshot, *args, **kwargs):
            requests = original_ordinary_requests(snapshot, *args, **kwargs)
            latest_ordinary_request.update(snapshot=snapshot, requests=requests)
            return requests

        request_patch = patch.object(
            relay, "_ordinary_requests", new=observe_ordinary_requests
        )
        request_patch.start()

    parameters_module = (
        sys.modules.get("custom_components.deltasol.parameters")
        if api is not None
        else None
    )
    original_plan_identity = getattr(parameters_module, "physical_plan_identity", None)
    plan_patch = None
    if callable(original_plan_identity):
        settings_plan_timing.update(available=True, reason=None)

        def measure_settings_plan(*parts):
            if not parts or parts[0] != "settings":
                return original_plan_identity(*parts)
            before = time.perf_counter()
            try:
                return original_plan_identity(*parts)
            finally:
                elapsed = time.perf_counter() - before
                settings_plan_timing["calls"] += 1
                settings_plan_timing["seconds"] += elapsed
                settings_plan_timing["maximum_seconds"] = max(
                    settings_plan_timing["maximum_seconds"], elapsed
                )

        plan_patch = patch.object(
            parameters_module, "physical_plan_identity", new=measure_settings_plan
        )
        plan_patch.start()
    no_instance_override = object()
    instance_listener_override = getattr(relay, "__dict__", {}).get(
        "async_update_listeners", no_instance_override
    )
    original_update_listeners = getattr(relay, "async_update_listeners", None)

    def measure_listener_publication(*args, **kwargs):
        before = time.monotonic()
        try:
            return original_update_listeners(*args, **kwargs)
        finally:
            elapsed = time.monotonic() - before
            listener_publication["calls"] += 1
            listener_publication["seconds"] += elapsed
            listener_publication["maximum_seconds"] = max(
                listener_publication["maximum_seconds"], elapsed
            )

    def planner_evidence(missing, snapshot):
        if snapshot is None:
            return {}
        requests_snapshot = latest_ordinary_request.get("snapshot")
        requests = latest_ordinary_request.get("requests", {})
        scopes = {}
        for kind, scope in requests.items():
            scopes[kind] = (
                None
                if scope is None
                else {
                    "names": sorted(scope.names)[:40],
                    "static_names": sorted(scope.static_names)[:40],
                    "relay_members": sorted(scope.relay_members)[:40],
                    "objects": [
                        repr(item) for item in sorted(scope.objects, key=repr)[:12]
                    ],
                    "rotate_inventory": scope.rotate_inventory,
                    "hardware_only": scope.hardware_only,
                }
            )
        catalog = relay._configuration_catalog()
        inventory = relay.telemetry.observed_inventory
        missing_names = {
            capability.setting.name
            for uid, capability in snapshot.known_settings.items()
            if uid in missing
        }
        p1 = snapshot.restoration_read_names(
            first_attempt=True,
            inventory=inventory,
            catalog=catalog,
            priority="P1",
        )
        p3 = snapshot.restoration_read_names(
            first_attempt=True,
            inventory=inventory,
            catalog=catalog,
            priority="P3",
        )
        return {
            "last_request_snapshot_current": requests_snapshot is snapshot,
            "scopes": scopes,
            "missing_runnable": {
                "P1": sorted(missing_names & p1),
                "P3": sorted(missing_names & p3),
                "unclassified": sorted(missing_names - p1 - p3)[:40],
            },
            "failed_objects": sorted(map(repr, snapshot.failed_objects)),
            "inventory_pending": repr(snapshot.inventory_pending),
            "retry_counts": {
                name: snapshot.retry_counts.get(name, 0) for name in missing_names
            },
            "property_reasons": {
                name: snapshot.property_reasons.get(name) for name in missing_names
            },
            "fair_cycle": {
                "phase": relay._grant_cycle.phase,
                "positions": list(relay._grant_cycle.positions),
                "shared_wait_kind": (
                    relay._grant_cycle.shared_wait[0]
                    if relay._grant_cycle.shared_wait is not None
                    else None
                ),
                "shared_wait_members": (
                    len(relay._grant_cycle.shared_wait[1])
                    if relay._grant_cycle.shared_wait is not None
                    else 0
                ),
            },
        }

    if callable(original_update_listeners):
        relay.async_update_listeners = measure_listener_publication

    def record_service(transport):
        for session in transport.get("recent_sessions", ()):
            attempt_id = session.get("attempt_id")
            if (
                type(attempt_id) is not int
                or attempt_id <= session_floor
                or attempt_id in seen_sessions
            ):
                continue
            seen_sessions.add(attempt_id)
            key = (
                session.get("base_priority"),
                session.get("effective_priority"),
                session.get("request_kind"),
                session.get("hard_reason"),
                bool(session.get("healthy_grant")),
            )
            totals = service_ledger.setdefault(
                key,
                {
                    "sessions": 0,
                    "physical_grants": 0,
                    "occupied_seconds": 0.0,
                    "service_seconds": 0.0,
                    "read_requests": 0,
                    "lookup_requests": 0,
                    "complete_plans": 0,
                    "expected_members": 0,
                    "completed_members": 0,
                },
            )
            completion = session.get("semantic_completion")
            if not isinstance(completion, dict):
                completion = {}
            plan_context = session.get("plan_identity")
            plan = (
                plan_context[0]
                if isinstance(plan_context, (tuple, list)) and plan_context
                else None
            )
            for member in set(completion.get("expected_members") or ()):
                evidence = semantic_members.setdefault(
                    member,
                    {
                        "expected_grants": 0,
                        "completed_grants": 0,
                        "physical_grants": 0,
                        "request_kinds": {},
                        "plan_identities": {},
                    },
                )
                evidence["expected_grants"] += 1
                evidence["completed_grants"] += member in set(
                    completion.get("completed_members") or ()
                )
                evidence["physical_grants"] += session.get("physical_grants") or 0
                for field, value in (
                    ("request_kinds", session.get("request_kind")),
                    ("plan_identities", plan),
                ):
                    if value is not None:
                        counts = evidence[field]
                        counts[value] = counts.get(value, 0) + 1
            phase_seconds = session.get("phase_seconds")
            if not isinstance(phase_seconds, dict):
                phase_seconds = {}
            totals["sessions"] += 1
            totals["physical_grants"] += session.get("physical_grants") or 0
            totals["occupied_seconds"] += session.get("occupied_seconds") or 0.0
            totals["service_seconds"] += phase_seconds.get("session") or 0.0
            totals["read_requests"] += session.get("read_requests") or 0
            totals["lookup_requests"] += session.get("lookup_requests") or 0
            totals["complete_plans"] += completion.get("complete") is True
            totals["expected_members"] += len(completion.get("expected_members") or ())
            totals["completed_members"] += len(
                completion.get("completed_members") or ()
            )
        return [
            {
                "base_priority": key[0],
                "effective_priority": key[1],
                "request_kind": key[2],
                "hard_reason": key[3],
                "healthy_grant": key[4],
                **values,
            }
            for key, values in sorted(
                service_ledger.items(), key=lambda item: repr(item[0])
            )
        ]

    try:
        async with asyncio.timeout(timeout):
            while (
                not relay.last_update_success
                or getattr(relay, "_control_recovery", False)
                or relay._pending_relay_recovery
                or (
                    require_idle
                    and (relay._pending_names or relay._pending_weekly_owners)
                )
                or relay.data is None
                or not expected
                <= (relay.data.capabilities.keys() | relay.data.configuration.keys())
                or (
                    observed_after is not None
                    and any(
                        (observed := relay.data.last_observation(uid)[1]) is None
                        or observed <= observed_after
                        for uid in expected
                    )
                )
            ):
                now = time.monotonic()
                if now - last_service_sample >= 1:
                    record_service(transport_health())
                    last_service_sample = now
                if now - last_progress >= 15:
                    snapshot = relay.data
                    live = (
                        snapshot.capabilities.keys() | snapshot.configuration.keys()
                        if snapshot is not None
                        else set()
                    )
                    transport = transport_health()
                    missing = expected - live
                    missing_kind = Counter()
                    if snapshot is not None:
                        for uid in missing:
                            if uid in getattr(snapshot, "known_relays", {}):
                                kind = "relay"
                            elif uid in getattr(snapshot, "known_settings", {}):
                                kind = "setting"
                            else:
                                kind = "unknown"
                            missing_kind[kind] += 1
                    wire_trace = trace or ()
                    completed_wire = [
                        row for row in wire_trace if row["end"] is not None
                    ]
                    progress = {
                        "elapsed_seconds": round(now - started, 1),
                        "expected_count": len(expected),
                        "missing_count": len(missing),
                        "missing_by_kind": dict(sorted(missing_kind.items())),
                        "missing_sample": sorted(missing)[:12],
                        "last_update_success": relay.last_update_success,
                        "control_recovery": getattr(relay, "_control_recovery", False),
                        "pending_relays": sorted(relay._pending_relay_recovery)[:12],
                        "pending_properties": sorted(relay._pending_names)[:12],
                        "load_wait_seconds": admission_wait("parameter_load_wait"),
                        "cooldown_seconds": admission_wait(
                            "parameter_cooldown_remaining"
                        ),
                        "physical_grants": transport.get("physical_grants"),
                        "healthy_grants": transport.get("healthy_physical_grants"),
                        "occupied_seconds": transport.get("occupied_grant_seconds"),
                        "peer_grants_since_wait": Peer.grants - peer_before[0],
                        "peer_reads_since_wait": Peer.reads - peer_before[1],
                        "peer_lookups_since_wait": Peer.lookups - peer_before[2],
                        "wire_service": {
                            "traced_grants": len(wire_trace),
                            "completed_grants": len(completed_wire),
                            "read_requests": sum(
                                len(row["read_indices"]) for row in wire_trace
                            ),
                            "read_responses": sum(
                                len(row["read_responses"]) for row in wire_trace
                            ),
                            "read_refusals": sum(
                                refused
                                for row in wire_trace
                                for _, _, refused in row["read_responses"]
                            ),
                            "recent_grants": [
                                {
                                    "grant": row["grant"],
                                    "start_seconds": round(row["start"] - started, 3),
                                    "duration_seconds": (
                                        round(row["end"] - row["start"], 3)
                                        if row["end"] is not None
                                        else None
                                    ),
                                    "lookup_count": len(row["lookup_hashes"]),
                                    "read_count": len(row["read_indices"]),
                                    "read_indices": sorted(
                                        {index for _, index in row["read_indices"]}
                                    )[:40],
                                    "responses": row["read_responses"][:40],
                                }
                                for row in wire_trace[-8:]
                            ],
                        },
                        "listener_publication": {
                            **listener_publication,
                            "seconds": round(listener_publication["seconds"], 3),
                            "maximum_seconds": round(
                                listener_publication["maximum_seconds"], 3
                            ),
                        },
                        "settings_plan_identity": {
                            "calls": settings_plan_timing["calls"],
                            "seconds": round(settings_plan_timing["seconds"], 6),
                            "maximum_seconds": round(
                                settings_plan_timing["maximum_seconds"], 6
                            ),
                        },
                        "planner": planner_evidence(missing, snapshot),
                        "service_ledger": record_service(transport),
                    }
                    print(
                        "NATIVE_CONTROL_COHORT_RECOVERY_PROGRESS "
                        + json.dumps(progress, sort_keys=True),
                        flush=True,
                    )
                    last_progress = now
                await asyncio.sleep(0.1)
    except TimeoutError as error:
        snapshot = relay.data
        live = (
            snapshot.capabilities.keys() | snapshot.configuration.keys()
            if snapshot is not None
            else set()
        )
        known = (
            snapshot.known_relays.keys() | snapshot.known_settings.keys()
            if snapshot is not None
            else set()
        )
        transport = transport_health()
        service = record_service(transport)
        trace_rows = trace if trace is not None else ()
        trace_origin = trace_rows[0]["start"] if trace_rows else started
        missing_ids = expected - live
        restoration = {}
        missing_details = []
        ordinary_requests = {}
        pending_selectors = []
        if snapshot is not None:
            from datetime import UTC, datetime

            inventory = relay.telemetry.observed_inventory
            catalog = relay._configuration_catalog()
            p1 = snapshot.restoration_read_names(
                first_attempt=True,
                inventory=inventory,
                catalog=catalog,
                priority="P1",
            )
            p3 = snapshot.restoration_read_names(
                first_attempt=True,
                inventory=inventory,
                catalog=catalog,
                priority="P3",
            )
            restoration = {
                "P1_runnable": sorted(p1),
                "P3_runnable": sorted(p3),
                "P1_known": sorted(
                    snapshot.restoration_read_names(first_attempt=True, priority="P1")
                ),
                "P3_known": sorted(
                    snapshot.restoration_read_names(first_attempt=True, priority="P3")
                ),
            }
            from custom_components.deltasol.configuration import (
                is_operating_control,
            )

            current_contracts = (
                tuple(snapshot.profile.settings_for(snapshot.changeset, catalog))
                if snapshot.profile is not None
                else ()
            )
            from custom_components.deltasol.parameters import (
                scheduled_setting_names,
            )

            effective_hints = {
                **relay._configuration_hints(),
                **snapshot.selector_hints,
            }
            currently_scheduled = scheduled_setting_names(
                current_contracts, effective_hints
            )
            selector_names = (
                dict(snapshot.selector_plan.selectors)
                if snapshot.selector_plan is not None
                else {}
            )

            def dependency_state(name, index):
                row = effective_hints.get(name)
                return {
                    "name": name,
                    "expected_index": index,
                    "observed_index": getattr(row, "index", None),
                    "status": getattr(row, "status", "pending"),
                    "cached": name in snapshot.cached_selectors,
                }

            pending_selectors = [
                dependency_state(name, index)
                for name, index in selector_names.items()
                if name not in snapshot.selector_hints
            ]
            inventory_addresses = {device.address for device in inventory}
            for uid in sorted(missing_ids):
                capability = snapshot.known_settings.get(uid)
                if capability is None:
                    missing_details.append(
                        {
                            "uid": uid,
                            "kind": (
                                "relay" if uid in snapshot.known_relays else "unknown"
                            ),
                        }
                    )
                    continue
                setting = capability.setting
                name = setting.name
                owner = setting.owner_address
                if owner is None and snapshot.controller is not None:
                    owner = snapshot.controller.address
                priority = "P1" if is_operating_control(setting) else "P3"
                candidates = [
                    candidate
                    for candidate in current_contracts
                    if candidate.name == name
                ]
                candidate_details = []
                for candidate in candidates:
                    layout = candidate.reference_observation_layout()
                    candidate_details.append(
                        {
                            "index": candidate.index,
                            "observation_contract_matches": (
                                candidate.observation_contract
                                == setting.observation_contract
                            ),
                            "scheduled": name in currently_scheduled,
                            "dependencies": [
                                dependency_state(dependency, index)
                                for dependency, index in layout.items()
                                if dependency != name
                            ],
                        }
                    )
                missing_details.append(
                    {
                        "uid": uid,
                        "name": name,
                        "priority": priority,
                        "retained": uid in snapshot.retained_settings,
                        "current_observation_contract": any(
                            candidate.observation_contract
                            == setting.observation_contract
                            for candidate in candidates
                        ),
                        "currently_scheduled": name in currently_scheduled,
                        "current_candidates": candidate_details,
                        "owner_address": owner,
                        "owner_present": (
                            owner in inventory_addresses if owner is not None else False
                        ),
                        "runnable": name in (p1 if priority == "P1" else p3),
                        "property_reason": snapshot.property_reasons.get(name),
                        "retry_count": snapshot.retry_counts.get(name, 0),
                        "suspended": snapshot.discovery_suspended(name),
                        "semantic_member_receipts": [],
                        "observed_at": (
                            snapshot.last_observation(uid)[1].isoformat()
                            if snapshot.last_observation(uid)[1]
                            else None
                        ),
                    }
                )
            if snapshot.profile is not None:
                from custom_components.deltasol.grant_protocol import plan_identity

                for item in missing_details:
                    capability = snapshot.known_settings.get(item["uid"])
                    if capability is None:
                        continue
                    item["semantic_member_receipts"] = []
                    for setting in current_contracts:
                        if (
                            setting.name != item["name"]
                            or setting.observation_contract
                            != capability.setting.observation_contract
                        ):
                            continue
                        member = plan_identity(
                            "setting_member_completion",
                            snapshot.controller,
                            snapshot.changeset,
                            setting.object_key(snapshot.profile.address),
                            setting.name,
                            setting.index,
                            tuple(sorted(setting.expected.items())),
                            setting.observation_contract,
                        )
                        item["semantic_member_receipts"].append(
                            {
                                "index": setting.index,
                                "member_identity": member,
                                **semantic_members.get(
                                    member,
                                    {
                                        "expected_grants": 0,
                                        "completed_grants": 0,
                                        "physical_grants": 0,
                                        "request_kinds": {},
                                        "plan_identities": {},
                                    },
                                ),
                            }
                        )
            requests = relay._ordinary_requests_for_interval(
                snapshot,
                now=datetime.now(UTC),
                interval=relay._operational_refresh_interval(),
                lead=relay._operational_refresh_lead(),
                persist_targets=False,
            )
            ordinary_requests = {
                kind: {
                    "names": sorted(scope.names),
                    "objects": sorted(scope.objects, key=repr),
                    "relays": scope.relays,
                    "rotate_inventory": scope.rotate_inventory,
                    "hardware_only": scope.hardware_only,
                }
                for kind, scope in requests.items()
            }
        missing_indices = {
            candidate["index"]
            for item in missing_details
            for candidate in item.get("current_candidates", ())
        } | {
            dependency["expected_index"]
            for item in missing_details
            for candidate in item.get("current_candidates", ())
            for dependency in candidate.get("dependencies", ())
        }
        traced_grants = [
            {
                "grant": row["grant"],
                "start_seconds": round(row["start"] - trace_origin, 3),
                "duration_seconds": (
                    round(row["end"] - row["start"], 3)
                    if row["end"] is not None
                    else None
                ),
                "lookup_count": len(row["lookup_hashes"]),
                "read_indices": sorted({index for _, index in row["read_indices"]})[
                    :40
                ],
                "read_count": len(row["read_indices"]),
                "refused_indices": sorted(
                    {index for index, _, refused in row["read_responses"] if refused}
                )[:20],
                "missing_member_responses": [
                    (index, value, refused)
                    for index, value, refused in row["read_responses"]
                    if index in missing_indices
                ],
            }
            for row in trace_rows[-12:]
        ]
        missing_member_responses = [
            {
                "grant": row["grant"],
                "start_seconds": round(row["start"] - trace_origin, 3),
                "duration_seconds": (
                    round(row["end"] - row["start"], 3)
                    if row["end"] is not None
                    else None
                ),
                "index": index,
                "value": value,
                "refused": refused,
            }
            for row in trace_rows
            for index, value, refused in row["read_responses"]
            if index in missing_indices
        ]
        completed_trace = [row for row in trace_rows if row["end"] is not None]
        intergrant_gaps = [
            max(0.0, current["start"] - prior["end"])
            for prior, current in pairwise(completed_trace)
        ]
        recent_sessions = tuple(transport.get("recent_sessions", ()))
        recent_service = {}
        for session in recent_sessions:
            key = (
                f"{session.get('base_priority')}/"
                f"{session.get('request_kind')}/"
                f"healthy={bool(session.get('healthy_grant'))}"
            )
            recent_service[key] = recent_service.get(key, 0) + 1
        details = {
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "expected_count": len(expected),
            "missing": sorted(missing_ids),
            "missing_count": len(missing_ids),
            "missing_details": missing_details,
            "current": relay.last_update_success,
            "last_exception": repr(relay.last_exception)[:500],
            "live_controls": len(live),
            "control_recovery": getattr(relay, "_control_recovery", False),
            "pending_relays": sorted(relay._pending_relay_recovery)[:20],
            "pending_relays_count": len(relay._pending_relay_recovery),
            "pending_properties": sorted(relay._pending_names)[:20],
            "pending_properties_count": len(relay._pending_names),
            "pending_weekly_owners": sorted(relay._pending_weekly_owners)[:20],
            "pending_weekly_owners_count": len(relay._pending_weekly_owners),
            "known_inventory": len(known),
            "missing_from_known_inventory": sorted(missing_ids - known),
            "missing_from_known_inventory_count": len(expected - live - known),
            "inventory_deadline": repr(getattr(relay, "_last_full_attempt", None)),
            "observed_after": (
                observed_after.isoformat() if observed_after is not None else None
            ),
            "expected_observations": {
                uid: (
                    (stamp.isoformat() if stamp is not None else None)
                    if snapshot is not None
                    else None
                )
                for uid in expected
                for stamp in (
                    snapshot.last_observation(uid)[1] if snapshot is not None else None,
                )
            },
            "inventory_cursor": getattr(snapshot, "inventory_cursor", None),
            "selector_cursor": getattr(snapshot, "selector_cursor", None),
            "inventory_pending": (
                {
                    "names": sorted(snapshot.inventory_pending[0]),
                    "cursor": snapshot.inventory_pending[1],
                }
                if snapshot.inventory_pending is not None
                else None
            ),
            "selectors": getattr(snapshot, "selector_coverage", None),
            "selector_pending_members": pending_selectors,
            "selector_pending_member_count": len(pending_selectors),
            "missing_currently_scheduled": sum(
                item.get("currently_scheduled", False) for item in missing_details
            ),
            "restoration": restoration,
            "ordinary_requests": ordinary_requests,
            "admission_wait": {
                "load_seconds": admission_wait("parameter_load_wait"),
                "cooldown_seconds": admission_wait("parameter_cooldown_remaining"),
            },
            "pending_property_reasons": {
                name: repr(snapshot.property_reasons.get(name))
                for name in sorted(relay._pending_names)[:20]
            }
            if snapshot is not None
            else {},
            "transport": repr(transport)[:1200],
            "recent_service": recent_service,
            "recent_service_count": len(recent_sessions),
            "service_ledger": service,
            "listener_publication": {
                **listener_publication,
                "seconds": round(listener_publication["seconds"], 3),
                "maximum_seconds": round(listener_publication["maximum_seconds"], 3),
            },
            "settings_plan_identity": {
                "calls": settings_plan_timing["calls"],
                "seconds": round(settings_plan_timing["seconds"], 6),
                "maximum_seconds": round(settings_plan_timing["maximum_seconds"], 6),
            },
            "planner": planner_evidence(missing_ids, snapshot),
            "intergrant_gap_seconds": {
                "count": len(intergrant_gaps),
                "mean": (
                    round(sum(intergrant_gaps) / len(intergrant_gaps), 3)
                    if intergrant_gaps
                    else None
                ),
                "maximum": round(max(intergrant_gaps), 3) if intergrant_gaps else None,
            },
            "missing_member_read_responses": missing_member_responses,
            "recent_sessions": [
                {
                    key: session.get(key)
                    for key in (
                        "attempt_id",
                        "base_priority",
                        "effective_priority",
                        "request_kind",
                        "hard_reason",
                        "healthy_grant",
                        "plan_identity",
                        "semantic_completion",
                        "read_requests",
                        "lookup_requests",
                        "occupied_seconds",
                        "physical_grants",
                        "success",
                    )
                }
                for session in recent_sessions[-12:]
            ],
            "physical_trace": {
                "records": len(trace_rows),
                "completed": sum(row["end"] is not None for row in trace_rows),
                "occupied_seconds": round(
                    sum(
                        row["end"] - row["start"]
                        for row in trace_rows
                        if row["end"] is not None
                    ),
                    3,
                ),
                "last_grants": traced_grants,
            },
            "peer": {
                "grants": Peer.grants,
                "reads": Peer.reads,
                "lookups": Peer.lookups,
                "grants_since_wait": Peer.grants - peer_before[0],
                "reads_since_wait": Peer.reads - peer_before[1],
                "lookups_since_wait": Peer.lookups - peer_before[2],
                "writes": Peer.writes,
                "saves": Peer.saves,
            },
        }
        print(
            "NATIVE_CONTROL_COHORT_RECOVERY_TIMEOUT "
            + json.dumps(details, sort_keys=True),
            flush=True,
        )
        raise AssertionError(
            "Native control cohort did not recover autonomously",
            details,
        ) from error
    finally:
        if callable(original_update_listeners):
            if instance_listener_override is no_instance_override:
                del relay.async_update_listeners
            else:
                relay.async_update_listeners = instance_listener_override
        if callable(original_discovery_summary):
            sensor_module.controller_discovery_summary = original_discovery_summary
        if plan_patch is not None:
            plan_patch.stop()
        if request_patch is not None:
            request_patch.stop()
        if owns_trace and Peer.cadence_trace is trace:
            Peer.cadence_trace = None


async def start_held_capture(hass, entry, button, *, after_offset=0):
    """Hold only the actual Discovery grant, never a background poll."""
    runtime = entry.runtime_data
    relay = vbus_owner(runtime)
    api = relay.api
    read_batch = api.read_configuration_batch
    armed = False

    def hold_batch(*args, **kwargs):
        nonlocal armed
        if not armed and runtime.capture.offset >= after_offset:
            armed = True
            Peer.offer_waiting.clear()
            Peer.offer_release.clear()
            Peer.hold_next_offer = True
        return read_batch(*args, **kwargs)

    Peer.offer_waiting.clear()
    Peer.offer_release.clear()
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    wait_seconds = {"priority": 0.0, "eligible": 0.0}
    try:
        with patch.object(api, "read_configuration_batch", new=hold_batch):
            await hass.services.async_call(
                "button", "press", {"entity_id": button}, blocking=True
            )

            async def wait_for_offer():
                while not Peer.offer_waiting.is_set():
                    if runtime.capture_task.done():
                        runtime.capture_task.result()
                        return False
                    # P0/P1/P2 restoration can legitimately defer Discovery.
                    # Preserve the 10s eligible-grant limit separately from
                    # the existing 90s autonomous restoration bound. Observe
                    # actual admission debt, not an unconditional longer wait.
                    priority = not armed and relay.has_priority_control_work()
                    started = time.monotonic()
                    await asyncio.sleep(0.01)
                    category = "priority" if priority else "eligible"
                    wait_seconds[category] += time.monotonic() - started
                    if wait_seconds["eligible"] >= 10:
                        return Peer.offer_waiting.is_set()
                return True

            try:
                offered = await asyncio.wait_for(wait_for_offer(), timeout=90)
            except TimeoutError:
                offered = False
            # The peer holds the offer before sending it. Its wire-grant
            # lock is only acquired on the first subsequent request. Prove
            # the exact capture has reached that boundary and owns the HA
            # admission lock; the peer must not have granted the bus yet.
            assert (
                offered
                and armed
                and not Peer.hold_next_offer
                and not Peer.offer_release.is_set()
                and relay._lock.locked()
                and not Peer.owner.locked()
            ), {
                "capture_batch_armed": armed,
                "admission_wait_seconds": wait_seconds,
                "capture_status": getattr(runtime.capture, "status", None),
                "capture_offset": getattr(runtime.capture, "offset", None),
                "capture_error": getattr(runtime.capture, "error", None),
                "http_current": runtime.coordinator.last_update_success,
                "parameter_current": relay.last_update_success,
                "control_recovery": getattr(relay, "_control_recovery", False),
                "grant_wait_reason": getattr(
                    runtime.capture, "grant_wait_reason", None
                ),
                "pending_relays": len(relay._pending_relay_recovery),
                "pending_properties": len(relay._pending_names),
                "pending_weekly_owners": len(relay._pending_weekly_owners),
                "owner_locked": relay._lock.locked(),
                "capture_waiting": relay._capture_waiting,
                "capture_turn": relay._capture_turn.is_set(),
                "observations_restored": relay._observations_restored,
                "restoration_names": sorted(
                    relay.data.restoration_read_names(
                        first_attempt=True,
                        inventory=relay.telemetry.observed_inventory,
                        catalog=relay._configuration_catalog(),
                    )
                ),
                "load_wait": api.parameter_load_wait(),
                "cooldown": api.parameter_cooldown_remaining(),
                "transport": api.parameter_transport_health(),
            }
        assert entry.runtime_data is runtime
        assert runtime.capture.status == "running"
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        print(
            "NATIVE_CONTRACT held capture admission PASS "
            f"priority={wait_seconds['priority']:.2f}s "
            f"eligible={wait_seconds['eligible']:.2f}s "
            f"offset={runtime.capture.offset}",
            flush=True,
        )
    except BaseException:
        Peer.hold_next_offer = False
        Peer.offer_release.set()
        raise
    return runtime.capture


async def native_active_capture_shutdown(
    hass, entry, button, directory, expected_config_count
):
    """Stop the actual HA owner while holding the next read-only capture grant."""
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    with patch("custom_components.deltasol.discovery.BATCH_SIZE", 1):
        runtime = entry.runtime_data
        capture = await start_held_capture(hass, entry, button, after_offset=1)
        try:
            assert capture.status == "running" and capture.offset == 1
            marker = {"started_at": capture.started_at, "offset": capture.offset}
            stop_task = asyncio.create_task(hass.async_stop(force=True))
            try:
                async with asyncio.timeout(5):
                    while not (
                        runtime.closing
                        or runtime.stop_capture
                        or runtime.capture_task.cancelling()
                    ):
                        await asyncio.sleep(0.01)
                assert not stop_task.done()
            finally:
                Peer.offer_release.set()
                await stop_task
        finally:
            Peer.offer_release.set()
    checkpoint = json.loads(
        (directory / ".storage" / f"deltasol.{entry.entry_id}.discovery").read_text(
            encoding="utf-8"
        )
    )["data"]
    assert checkpoint["resume"] is True
    assert checkpoint["capture"]["started_at"] == marker["started_at"]
    # Restart must retain the actual committed prefix, including a batch
    # that finished safely while shutdown drained the held operation.
    committed = checkpoint["capture"]["offset"]
    assert marker["offset"] <= committed < expected_config_count
    marker["offset"] = committed
    (directory / "qualification-active.json").write_text(
        json.dumps(marker), encoding="utf-8"
    )
    assert not Peer.owner.locked()
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
    print(
        f"NATIVE_CONTRACT active capture shutdown PASS offset={committed}",
        flush=True,
    )
    return marker


async def native_active_capture_reload(hass, entry, registry, button):
    """Reload a real held grant, retaining the committed capture checkpoint."""
    from homeassistant.exceptions import HomeAssistantError

    async with asyncio.timeout(120):
        with patch("custom_components.deltasol.discovery.BATCH_SIZE", 1):
            active = await start_held_capture(hass, entry, button, after_offset=1)
        started_at = active.started_at
        retiring = vbus_owner(entry.runtime_data)
        mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
        reload_task = asyncio.create_task(
            hass.config_entries.async_reload(entry.entry_id)
        )
        try:
            async with asyncio.timeout(5):
                while not retiring.runtime.closing:
                    await asyncio.sleep(0.01)
            assert not reload_task.done()
            assert retiring.closing and retiring._lock.locked()
            # Admission closes immediately, rather than queueing behind the
            # held grant. Neither native owner entrypoint may mutate now.
            for operation in (
                retiring.async_set_mode(SELECT_UID, "Off"),
                retiring.async_set_configuration("not-admitted", True),
            ):
                try:
                    await asyncio.wait_for(operation, timeout=1)
                except HomeAssistantError as error:
                    assert "unavailable" in str(error), error
                else:
                    raise AssertionError("Retiring owner admitted a mutation")
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        finally:
            Peer.offer_release.set()
            assert await reload_task
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        await await_parameter_start(entry)
        resumed = entry.runtime_data.capture
        relay = vbus_owner(entry.runtime_data)
        capture_task = entry.runtime_data.capture_task
        assert resumed.started_at == started_at and resumed.offset >= 1, {
            "started_at": resumed.started_at,
            "expected_started_at": started_at,
            "offset": resumed.offset,
            "status": resumed.status,
            "error": resumed.error,
            "resume_on_load": entry.runtime_data.resume_on_load,
            "capture_task_done": (
                capture_task.done() if capture_task is not None else None
            ),
            "grant_wait_reason": resumed.grant_wait_reason,
            "parameter_current": relay.last_update_success,
            "control_recovery": relay._control_recovery,
            "pending_relays": sorted(relay._pending_relay_recovery),
            "pending_properties": sorted(relay._pending_names),
            "pending_weekly_owners": sorted(relay._pending_weekly_owners),
            "load_wait": relay.api.parameter_load_wait(),
            "cooldown": relay.api.parameter_cooldown_remaining(),
            "transport": relay.api.parameter_transport_health(),
        }
        if entry.runtime_data.capture_task:
            await entry.runtime_data.capture_task
        assert resumed.status == "complete" and resumed.offset == 3
        percent = registry.async_get_entity_id(
            "sensor", "deltasol", f"{entry.entry_id}_configuration_discovery_progress"
        )
        assert percent and float(hass.states.get(percent).state) == 100
    print("NATIVE_CONTRACT active capture reload/resume PASS", flush=True)


async def native_fixed_module_relay(
    hass, entry, registry, *, stale_roundtrip=None, exercise_browser=False
):
    """Reuse the fixed EM1 fixture for native and enabled-panel journeys."""
    from homeassistant.auth.const import GROUP_ID_ADMIN

    assert stale_roundtrip is not None or exercise_browser
    relay = vbus_owner(entry.runtime_data)
    select = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
    em = registry.async_get_entity_id("select", "deltasol", EM_UID)
    assert select and em
    expected = (
        relay.data.capabilities.keys()
        | relay.data.configuration.keys()
        | relay.data.known_relays.keys()
    )
    await await_native_control_recovery(relay, expected)
    assert Peer.em_mode == 2 and hass.states.get(em).state == "Auto"
    assert Peer.mode == 2 and hass.states.get(select).state == "Auto"
    # Field-equivalent EM1 R1: fixed mode, separate exact module feedback
    # source, and the same logical native entity as the variable-mode case.
    original_speed = Peer.em_speed_control
    original_packets = dict(Peer.module_temperature_packets)
    original_output = Peer.em_actual_speed
    main_mode = Peer.mode
    module_uid = "isolated-gateway_00_0010_7E61_0100__012_1_0"

    async def observe_speed_contract(speed_control):
        # A foreground command can leave dependency reads ahead of routine
        # relay work. Drain that real plan, then let normal polling confirm
        # the externally changed wire value. Do not edit the capability.
        from datetime import UTC, datetime

        await await_native_control_recovery(relay)
        changed_at = datetime.now(UTC)
        make_relay_observations_due(relay)
        await relay.async_refresh()
        async with asyncio.timeout(90):
            while True:
                cap = relay.data.capabilities.get(EM_UID)
                stamp = relay.data.last_observation(EM_UID)[1]
                if (
                    relay.last_update_success
                    and cap is not None
                    and cap.speed_control is speed_control
                    and stamp is not None
                    and stamp >= changed_at
                ):
                    break
                await asyncio.sleep(0.1)
        await hass.async_block_till_done()
        assert registry.async_get_entity_id("select", "deltasol", EM_UID) == em
        assert hass.states.get(em).attributes["speed_control"] is speed_control

    try:
        Peer.em_speed_control = 0
        Peer.module_temperature_packets = {**original_packets, "7E61": (30.0, "°C")}
        initial_output = 0 if stale_roundtrip is not None else 100
        Peer.em_actual_speed = initial_output
        await relay.telemetry.async_refresh()
        await observe_speed_contract(False)
        assert hass.states.get(em).attributes["options"] == ["Auto", "Off", "On"]
        feedback_entity = registry.async_get_entity_id("sensor", "deltasol", module_uid)
        assert feedback_entity
        assert (
            registry.async_get(feedback_entity).device_id
            == registry.async_get(em).device_id
        )
        assert float(hass.states.get(feedback_entity).state) == initial_output
        speed_entities = [
            registry.async_get_entity_id(
                "number", "deltasol", f"isolated-gateway_7112_{name}_configuration"
            )
            for name in ("Relais_Modul1_R1_MinDrehzahl", "Relais_Modul1_R1_MaxDrehzahl")
        ]
        assert all(speed_entities), speed_entities
        assert all(
            hass.states.get(entity).state == "unavailable" for entity in speed_entities
        )
        # The speed settings cease to apply to a fixed relay; all
        # previously installed relay identities must still be observed.
        fixed_cohort = relay.data.capabilities.keys() | relay.data.configuration.keys()
        assert {SELECT_UID, EM_UID} <= fixed_cohort
        assert expected & relay.data.known_relays.keys() <= fixed_cohort

        if stale_roundtrip is not None:

            async def feedback(option):
                # A mode is not a measurement: the peer deliberately leaves
                # actual speed unchanged until a separate HTTP packet arrives.
                assert Peer.mode == main_mode
                assert hass.states.get(select).state == "Auto"
                prior = 0 if option == "On" else 100
                assert float(hass.states.get(feedback_entity).state) == prior
                if option == "On":
                    Peer.em_actual_speed = 100
                    Peer.packet_timestamp += 1
                    Peer.snapshot_timestamp = Peer.packet_timestamp
                    await relay.telemetry.async_refresh()
                    assert float(hass.states.get(feedback_entity).state) == 100
                # Auto may legitimately leave the physical output running.

            await stale_roundtrip(
                em, lambda: Peer.em_mode, "M1_R1", fixed_cohort, feedback
            )
            assert Peer.em_mode == 2 and Peer.mode == main_mode
            assert float(hass.states.get(feedback_entity).state) == 100
            assert all(
                hass.states.get(entity).state == "unavailable"
                for entity in speed_entities
            )
        if exercise_browser:
            # The same installed-HA browser contract is used in developer
            # smoke and full packaged qualification, including a real held
            # grant and full Engineering report, not a second mock UI.
            browser_admin = await hass.auth.async_create_user(
                "Fixed module browser verifier", group_ids=[GROUP_ID_ADMIN]
            )
            browser_before = (Peer.writes, Peer.saves, Peer.bulk_saves)
            try:
                await qualify_native_browser(
                    hass,
                    browser_admin,
                    entry.entry_id,
                    relay_output=em,
                    exercise_relay=True,
                    module_relay=True,
                )
            finally:
                await hass.auth.async_remove_user(browser_admin)
            assert Peer.em_mode == 2 and Peer.mode == main_mode
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == (
                browser_before[0] + 2,
                browser_before[1],
                browser_before[2],
            )
            assert float(hass.states.get(feedback_entity).state) == 100
    finally:
        Peer.em_speed_control = original_speed
        Peer.module_temperature_packets = original_packets
        Peer.em_actual_speed = original_output
        await relay.telemetry.async_refresh()
        await observe_speed_contract(bool(original_speed))
    await await_native_control_recovery(relay, expected)
    assert registry.async_get_entity_id("select", "deltasol", EM_UID) == em
    assert hass.states.get(em).attributes["options"] == ["Auto", "Off", "Min", "Max"]
    assert [float(hass.states.get(entity).state) for entity in speed_entities] == [
        Peer.settings[2170],
        Peer.settings[2171],
    ]
    print("NATIVE_CONTRACT fixed EM1 R1 mode and independent output PASS", flush=True)


def require_unresolved_relay_mode(hass, entity_id, last_mode, *, before=None):
    """A retained binding is not evidence of a current relay value."""
    from datetime import datetime

    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    assert state.state in ("unknown", "unavailable"), state
    if state.state == "unknown":
        assert state.attributes["command_identity_current"] is True, state
        assert state.attributes["last_observed_mode"] == last_mode, state
        assert state.attributes["freshness"] == "stale_last_known", state
        observed = state.attributes["last_observed_at"]
        assert observed, state
        if before is not None:
            assert datetime.fromisoformat(observed) < before, state
    return state


async def native_failed_action_recovery(
    hass, entry, registry, *, restore=False, exercise_browser=False
):
    """Failed command, autonomous full recovery, then two real native actions."""
    from aiohttp import ClientSession
    from homeassistant.auth.const import GROUP_ID_ADMIN
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import entity_registry as er

    runtime = entry.runtime_data
    relay = vbus_owner(runtime)
    unit_uid = "isolated-gateway_7112_TemperatureHysteresisSelector_configuration"
    select = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
    em = registry.async_get_entity_id("select", "deltasol", EM_UID)
    display = registry.async_get_entity_id("select", "deltasol", unit_uid)
    assert select and em and display
    expected = (
        relay.data.capabilities.keys()
        | relay.data.configuration.keys()
        | relay.data.known_relays.keys()
        | {SELECT_UID, EM_UID, unit_uid}
    )

    async def require_recovery(values):
        """Wait for unchanged public values, without requesting a refresh."""

        def read_states():
            return {
                entity_id: state.state
                if (state := hass.states.get(entity_id))
                else None
                for entity_id in values
            }

        try:
            async with asyncio.timeout(30):
                while read_states() != values:
                    await asyncio.sleep(0.1)
        except TimeoutError as error:
            raise AssertionError(
                "Native controls did not recover autonomously",
                {"expected": values, "actual": read_states()},
            ) from error

    async def set_mode(entity_id, option):
        state = hass.states.get(entity_id)
        assert state and state.state not in ("unknown", "unavailable"), (
            entity_id,
            state,
        )
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": entity_id, "option": option},
            blocking=True,
        )
        assert hass.states.get(entity_id).state == option, (
            entity_id,
            option,
            hass.states.get(entity_id).state,
            Peer.mode,
            Peer.settings[60],
        )

    # The independently known fixture values must be present before the fault.
    await require_recovery({select: "Off", em: "Auto", display: "°C"})
    assert Peer.mode == 0 and Peer.settings[60] == 0
    # A pre-fault native cohort is an observable preservation baseline, not
    # a list obtained from a private coordinator or its discovery result.
    before_states = {
        row.entity_id: state.state
        for row in er.async_entries_for_config_entry(registry, entry.entry_id)
        if row.platform == "deltasol"
        and row.disabled_by is None
        and row.domain in ("select", "number", "switch", "text")
        and (state := hass.states.get(row.entity_id)) is not None
        and state.state not in ("unknown", "unavailable")
    }
    assert {select, em, display} <= before_states.keys()
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    denied = Peer.denied_offers
    # The network peer withholds new grants for the duration of the request.
    # Background traffic cannot accidentally consume a one-shot fault.
    Peer.deny_offers = True
    try:
        try:
            await set_mode(select, "Auto")
        except HomeAssistantError:
            pass
        else:
            raise AssertionError("Failed acquisition reported success")
        assert Peer.denied_offers > denied, "No independent grant fault observed"
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        assert Peer.mode == 0
        observed = hass.states.get(select)
        assert observed.state in ("Off", "unknown", "unavailable"), observed
        if observed.state == "unknown":
            # A retained, verified command binding is not a current mode.
            assert observed.attributes["command_identity_current"] is True
            assert observed.attributes["last_observed_mode"] == "Off"
    finally:
        Peer.deny_offers = False
    await require_recovery(before_states)
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
    print(
        f"NATIVE_BLACK_BOX grant rejection and recovery PASS count={len(before_states)}",
        flush=True,
    )
    api = relay.api
    set_relay_mode = api.set_relay_mode

    # Hold the real command's bus acquisition, not an artificial UI promise.
    # The independent HTTP coordinator and HA loop must remain available.
    def hold_action_offer(*args, **kwargs):
        Peer.hold_next_offer = True
        return set_relay_mode(*args, **kwargs)

    Peer.offer_waiting.clear()
    Peer.offer_release.clear()
    with patch.object(api, "set_relay_mode", new=hold_action_offer):
        action = asyncio.create_task(set_mode(select, "Auto"))
        try:
            assert await asyncio.to_thread(Peer.offer_waiting.wait, 10)
            assert not action.done()
            started = time.monotonic()
            await asyncio.wait_for(relay.telemetry.async_refresh(), timeout=3)
            independent_seconds = time.monotonic() - started
            assert relay.telemetry.last_update_success
            assert not action.done()
            assert hass.states.get(select).state == "Off"
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
            print(
                "NATIVE_CONTRACT telemetry during held relay command "
                f"seconds={independent_seconds:.3f}",
                flush=True,
            )
            # Exercise an unrelated authenticated HA API request while the
            # same physical grant is still blocked, not after its release.
            origin = qualification_origin(hass)
            user = await hass.auth.async_create_user(
                "Held action API verifier", group_ids=[GROUP_ID_ADMIN]
            )
            token = await hass.auth.async_create_refresh_token(
                user, client_id=origin + "/"
            )
            try:
                access = hass.auth.async_create_access_token(token)
                async with ClientSession() as session:
                    started = time.monotonic()
                    async with asyncio.timeout(3):
                        async with session.get(
                            origin + "/api/config",
                            headers={"Authorization": f"Bearer {access}"},
                        ) as response:
                            assert response.status == 200
                            config = await response.json()
                    api_seconds = time.monotonic() - started
                    assert config["version"]
                assert not action.done()
                assert hass.states.get(select).state == "Off"
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
                print(
                    "NATIVE_CONTRACT independent HA API during held relay command "
                    f"seconds={api_seconds:.3f}",
                    flush=True,
                )
            finally:
                hass.auth.async_remove_refresh_token(token)
                await hass.auth.async_remove_user(user)
        finally:
            Peer.offer_release.set()
            await action
    await set_mode(display, "°F")
    assert Peer.mode == 2 and Peer.settings[60] == 1
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == (
        mutations[0] + 1,
        mutations[1] + 1,
        mutations[2],
    )

    # Exercise the same stale-cache command lifecycle for both fixed outputs.
    async def stale_roundtrip(entity_id, peer_mode, logical_key, cohort, feedback=None):
        telemetry = relay.telemetry
        original_packets = (
            Peer.packet_timestamp,
            Peer.snapshot_timestamp,
            Peer.all_packet_timestamps,
        )
        try:
            Peer.all_packet_timestamps = True
            Peer.packet_timestamp = int(time.time())
            Peer.snapshot_timestamp = Peer.packet_timestamp
            await telemetry.async_refresh()
            await await_native_control_recovery(relay, cohort)
            before = (Peer.writes, Peer.saves, Peer.bulk_saves)
            Peer.post_write_renewal = {
                "mutations": before,
                "waiting": False,
                "cached": 0,
                "renewed": 0,
                "hold": True,
            }
            await set_mode(entity_id, "On")
            assert Peer.post_write_renewal["renewed"] == 0
            assert peer_mode() == 4 and Peer.writes == before[0] + 1
            # A second native mutation must not wait for global renewal
            # when the exact target identity is still current.
            assert hass.states.get(entity_id).attributes["command_identity_current"]
            await set_mode(entity_id, "Auto")
            assert peer_mode() == 2 and Peer.writes == before[0] + 2
            assert Peer.post_write_renewal["renewed"] == 0
            await set_mode(entity_id, "On")
            assert peer_mode() == 4 and Peer.writes == before[0] + 3
            if feedback is not None:
                await feedback("On")
            # The independent peer holds old HTTP measurements, not VBus
            # readback. The activation-only registration exception still
            # requires direct current module presence, unlike local relays.
            await relay.async_refresh()
            Peer.snapshot_timestamp += 55
            await telemetry.async_refresh()
            if logical_key == "M1_R1":
                capability = relay.data.known_relays[EM_UID]
                if capability.registration_source == "activation_and_observed_module":
                    require_stale_module_admission(hass, entity_id, relay, EM_UID)
                    rejected = (Peer.writes, Peer.saves, Peer.bulk_saves)
                    try:
                        await hass.services.async_call(
                            "select",
                            "select_option",
                            {"entity_id": entity_id, "option": "Auto"},
                            blocking=True,
                        )
                    except HomeAssistantError:
                        pass
                    require_stale_module_admission(hass, entity_id, relay, EM_UID)
                    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == rejected
                    assert peer_mode() == 4
                    # Renew just the independent direct module packet; all
                    # controller measurements and global post-write renewal
                    # remain held. No fabricated HA data or test-side SET.
                    Peer.module_packet_timestamp = Peer.snapshot_timestamp
                    await telemetry.async_refresh()
                    await await_native_control_recovery(relay, cohort)
            assert hass.states.get(entity_id).state == "On", (
                hass.states.get(entity_id),
                logical_key,
            )
            packet_before = Peer.packet_timestamp
            await asyncio.wait_for(set_mode(entity_id, "Auto"), timeout=30)
            assert Peer.packet_timestamp == packet_before
            assert peer_mode() == 2
            assert Peer.post_write_renewal["renewed"] == 0
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == (
                before[0] + 4,
                before[1],
                before[2],
            )
            assert hass.states.get(entity_id).state == "Auto"
            # Only the external peer renews the HTTP source; a successful
            # VBus write may not synthesize a fresh HTTP packet.
            Peer.module_packet_timestamp = None
            Peer.post_write_renewal["hold"] = False
            await await_post_write_renewal(relay, packet_before)
            assert Peer.writes == before[0] + 4
            evidence = relay.last_relay_action
            assert evidence["relay"] == logical_key
            assert evidence["requested_mode"] == "Auto"
            assert evidence["outcome"] == "confirmed"
            assert not evidence["cancelled"]
            offsets = evidence["phase_offsets_seconds"]
            assert set(offsets) == {"admitted", "dispatched", "readback", "published"}
            assert 0 <= offsets["admitted"] <= offsets["dispatched"]
            assert offsets["dispatched"] <= offsets["readback"] <= offsets["published"]
            assert offsets["published"] <= evidence["elapsed_seconds"]
            if feedback is not None:
                await feedback("Auto")
            print(
                f"NATIVE_CONTRACT stale cache On-to-Auto renewal PASS {logical_key}",
                flush=True,
            )
        finally:
            Peer.post_write_renewal = None
            Peer.module_packet_timestamp = None
            (
                Peer.packet_timestamp,
                Peer.snapshot_timestamp,
                Peer.all_packet_timestamps,
            ) = original_packets
            await telemetry.async_refresh()

    await stale_roundtrip(select, lambda: Peer.mode, "R4", expected)

    await native_fixed_module_relay(
        hass,
        entry,
        registry,
        stale_roundtrip=stale_roundtrip,
        exercise_browser=exercise_browser,
    )

    # A refused mode read withdraws that observation, not an independently
    # verified stable binding. A historical Auto is never current readback.
    # Exercise an exact correlated refusal on each relay family through the
    # actual independent peer. A healthy sibling must still accept commands.
    for target, sibling, index in (
        (select, em, RELAY),
        (em, select, EM_RELAY),
    ):
        await await_native_control_recovery(relay, expected)
        assert hass.states.get(target).state == "Auto"
        assert hass.states.get(sibling).state == "Auto"
        unit_before = hass.states.get(display).state
        before = (Peer.writes, Peer.saves, Peer.bulk_saves)

        def refuse_target_read(*args, index=index, **kwargs):
            Peer.refuse_after_save = (index, Peer.saves, 0)
            return set_relay_mode(*args, **kwargs)

        target_mode = "Max" if target == em else "On"
        assert target_mode in hass.states.get(target).attributes["options"]
        try:
            with patch.object(api, "set_relay_mode", new=refuse_target_read):
                try:
                    await set_mode(target, target_mode)
                except HomeAssistantError as error:
                    # This peer injects a correlated negative read response.
                    # Strict capability reads preserve that precise refusal,
                    # rather than returning an unresolved relay capability.
                    assert str(error) == "Controller refused parameter read"
                else:
                    raise AssertionError("Refused relay preflight reported success")
            require_unresolved_relay_mode(hass, target, "Auto")
            assert relay.last_update_success
            assert hass.states.get(sibling).state == "Auto"
            assert hass.states.get(display).state == unit_before
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == before
            # The fixed-mode helper restores the original variable-speed
            # EM contract. Exercise its valid Max mode, not fixed-mode On.
            sibling_mode = "Max" if sibling == em else "On"
            assert sibling_mode in hass.states.get(sibling).attributes["options"]
            await set_mode(sibling, sibling_mode)
            await set_mode(sibling, "Auto")
            require_unresolved_relay_mode(hass, target, "Auto")
            assert hass.states.get(display).state == unit_before
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == (
                before[0] + 2,
                before[1],
                before[2],
            )
        finally:
            Peer.refuse_after_save = None
        await await_native_control_recovery(relay, expected)
        assert hass.states.get(target).state == "Auto"
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == (
            before[0] + 2,
            before[1],
            before[2],
        )
        print(f"NATIVE_CONTRACT scoped relay refusal PASS {target}", flush=True)

    # Successful HTTP transport is not proof of a complete source snapshot.
    # A missing commissioned BX Plus source must not erase the independent
    # HQM/EM observations or manufacture command authority.
    telemetry = relay.telemetry
    hqm = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{HQM_SENSOR_UID}"
    )
    module_sensor = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{EM_SENSOR_UID}"
    )
    assert hqm and module_sensor
    independent = {
        entity: hass.states.get(entity).state for entity in (hqm, module_sensor)
    }
    assert all(
        value not in ("unknown", "unavailable") for value in independent.values()
    )
    before = (Peer.writes, Peer.saves, Peer.bulk_saves)
    Peer.controller_packet_missing = True
    try:
        await telemetry.async_refresh()
        assert telemetry.last_update_success
        assert telemetry.http_recovery_reason == "controller_identity_unconfirmed"
        assert telemetry.update_interval.total_seconds() == 5
        assert hass.states.get(select).state == "unavailable"
        assert hass.states.get(em).state == "unavailable"
        assert all(
            hass.states.get(entity).state == value
            for entity, value in independent.items()
        )
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == before
    finally:
        Peer.controller_packet_missing = False
        await telemetry.async_refresh()
    assert telemetry.http_recovery_reason is None
    await await_native_control_recovery(relay, expected)
    assert hass.states.get(select).state == "Auto"
    assert hass.states.get(em).state == "Auto"
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == before
    print("NATIVE_CONTRACT partial HTTP controller-source recovery PASS", flush=True)

    # Real cancellation after dispatch, before the held physical grant has
    # returned. The executor must drain and release, and recovery must read
    # the result rather than replay the interrupted command.
    await await_native_control_recovery(relay, expected)
    before = (Peer.writes, Peer.saves, Peer.bulk_saves)
    Peer.offer_waiting.clear()
    Peer.offer_release.clear()
    with patch.object(api, "set_relay_mode", new=hold_action_offer):
        action = asyncio.create_task(relay.async_set_mode(SELECT_UID, "On"))
        try:
            assert await asyncio.to_thread(Peer.offer_waiting.wait, 10)
            action.cancel()
            await asyncio.sleep(0)
            assert not action.done() and relay._lock.locked()
        finally:
            Peer.offer_release.set()
            try:
                await action
            except asyncio.CancelledError:
                pass
            else:
                raise AssertionError("Dispatched relay cancellation did not propagate")
    assert Peer.mode == 4 and Peer.writes == before[0] + 1
    assert relay.last_relay_action["cancelled"]
    assert relay.last_relay_action["outcome"] == "dispatched_outcome_unconfirmed"
    await await_native_control_recovery(relay, expected)
    assert hass.states.get(select).state == "On"
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == (
        before[0] + 1,
        before[1],
        before[2],
    )
    await set_mode(select, "Auto")
    assert Peer.mode == 2 and Peer.writes == before[0] + 2
    print(
        "NATIVE_CONTRACT cancelled relay dispatch and no-replay recovery PASS",
        flush=True,
    )
    if restore:
        await set_mode(display, "°C")
        await set_mode(select, "Off")
        assert Peer.mode == 0 and Peer.settings[60] == 0
    print("NATIVE_CONTRACT failed action and full native recovery PASS", flush=True)


async def native_transport_fault_recovery(relay):
    """Recover the pre-fault cohort, including the next native action targets."""
    # Do not derive the acceptance cohort from a partially recovered snapshot.
    # Known relay identities establish read demand, never live write authority.
    expected = (
        relay.data.capabilities.keys()
        | relay.data.configuration.keys()
        | relay.data.known_relays.keys()
        | {
            SELECT_UID,
            EM_UID,
            "isolated-gateway_7112_TemperatureHysteresisSelector_configuration",
        }
    )
    await await_native_control_recovery(relay, expected)
    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    Peer.release_silence = 1
    make_relay_observations_due(relay)
    await relay.async_refresh()
    assert relay.last_update_success
    Peer.release_other_first = True
    make_relay_observations_due(relay)
    await relay.async_refresh()
    assert relay.last_update_success
    fault_peer_before = (Peer.grants, Peer.reads, Peer.lookups)
    Peer.failed_release_sessions = 1
    Peer.silent_offers = 1
    make_relay_observations_due(relay)
    await relay.async_refresh()
    fault_stage = "fault_injection_consumption"
    fault_started = time.monotonic()
    fault_deadline = fault_started + 90
    last_fault_progress = fault_started
    try:
        async with asyncio.timeout_at(fault_deadline):
            while Peer.failed_release_sessions or Peer.silent_offers:
                # Another eligible grant may precede the injected fault. A
                # still-healthy cohort does not prove that it was exercised.
                now = time.monotonic()
                if now - last_fault_progress >= 15:
                    transport = relay.api.parameter_transport_health() or {}
                    progress = {
                        "elapsed_seconds": round(now - fault_started, 1),
                        "failed_release_sessions": Peer.failed_release_sessions,
                        "silent_offers": Peer.silent_offers,
                        "physical_grants": transport.get("physical_grants"),
                        "healthy_grants": transport.get("healthy_physical_grants"),
                        "occupied_seconds": transport.get("occupied_grant_seconds"),
                        "load_wait_seconds": relay.api.parameter_load_wait(),
                        "cooldown_seconds": relay.api.parameter_cooldown_remaining(),
                        "peer_grants_since_fault": Peer.grants - fault_peer_before[0],
                        "peer_reads_since_fault": Peer.reads - fault_peer_before[1],
                        "peer_lookups_since_fault": Peer.lookups - fault_peer_before[2],
                    }
                    print(
                        "NATIVE_TRANSPORT_FAULT_INJECTION_PROGRESS "
                        + json.dumps(progress, sort_keys=True),
                        flush=True,
                    )
                    last_fault_progress = now
                await asyncio.sleep(0.1)
        fault_stage = "cohort_recovery"
        remaining = fault_deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        # Let cohort recovery report its exact timeout state within the same
        # overall acceptance window instead of canceling it with a second timer.
        await await_native_control_recovery(relay, expected, timeout=remaining)
    except TimeoutError as error:
        missing = expected - (
            relay.data.capabilities.keys() | relay.data.configuration.keys()
        )
        transport = relay.api.parameter_transport_health() or {}
        recent_sessions = transport.get("recent_sessions", ())
        details = {
            "stage": fault_stage,
            "elapsed_seconds": round(time.monotonic() - fault_started, 3),
            "missing": sorted(missing),
            "missing_count": len(missing),
            "update_success": relay.last_update_success,
            "control_recovery": relay._control_recovery,
            "pending_relays": sorted(relay._pending_relay_recovery),
            "pending_properties": sorted(relay._pending_names)[:20],
            "fault_flags": {
                "failed_release_sessions": Peer.failed_release_sessions,
                "silent_offers": Peer.silent_offers,
            },
            "peer_grants_since_fault": Peer.grants - fault_peer_before[0],
            "peer_reads_since_fault": Peer.reads - fault_peer_before[1],
            "peer_lookups_since_fault": Peer.lookups - fault_peer_before[2],
            "admission_wait": {
                "load_seconds": relay.api.parameter_load_wait(),
                "cooldown_seconds": relay.api.parameter_cooldown_remaining(),
            },
            "transport": {
                key: transport.get(key)
                for key in (
                    "sessions",
                    "physical_grants",
                    "healthy_physical_grants",
                    "read_requests",
                    "lookup_requests",
                    "occupied_grant_seconds",
                    "failed_sessions",
                    "release_failures",
                    "release_deadline_misses",
                    "release_recoveries",
                    "physical_recovery_pending",
                    "read_resync_attempts",
                    "read_resync_successes",
                )
            },
            "recent_sessions": [
                {
                    key: session.get(key)
                    for key in (
                        "attempt_id",
                        "base_priority",
                        "effective_priority",
                        "request_kind",
                        "hard_reason",
                        "physical_grants",
                        "healthy_grant",
                        "occupied_seconds",
                        "success",
                        "release_confirmation",
                        "release_deadline_misses",
                        "release_unconfirmed",
                        "release_recovered",
                        "read_requests",
                        "lookup_requests",
                    )
                }
                for session in recent_sessions[-8:]
            ],
        }
        print(
            "NATIVE_TRANSPORT_FAULT_RECOVERY_TIMEOUT "
            + json.dumps(details, sort_keys=True),
            flush=True,
        )
        raise AssertionError(
            "Autonomous pre-fault cohort recovery incomplete",
            details,
        ) from error
    assert not Peer.release_silence and not Peer.release_other_first
    assert not Peer.failed_release_sessions and not Peer.silent_offers
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
    print(
        f"NATIVE_CONTRACT transport fault cohort recovery PASS count={len(expected)}",
        flush=True,
    )


async def native_vbus_performance_test(hass, entry, registry):
    """Native diagnostic action, live options and persisted read-only reports."""
    from datetime import UTC, datetime, timedelta

    manifest = json.loads(
        Path(
            hass.config.path("custom_components", "deltasol", "manifest.json")
        ).read_text(encoding="utf-8")
    )
    release_version = manifest["version"]
    assert isinstance(release_version, str) and release_version
    runtime = entry.runtime_data
    relay = vbus_owner(runtime)
    owner_type = type(relay)
    test = runtime.performance_test
    button = registry.async_get_entity_id(
        "button", "deltasol", f"{entry.entry_id}_vbus_performance_test"
    )
    assert button
    assert test.periodic == entry.options.get("periodic_vbus_performance_test", True)
    original = {
        uid: cap.current_option
        for uid, cap in relay.data.known_relays.items()
        if cap.current_option != "Auto"
    }

    async def set_mode(uid, option):
        entity = registry.async_get_entity_id("select", "deltasol", uid)
        assert entity and option is not None
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": entity, "option": option},
            blocking=True,
        )
        assert hass.states.get(entity).state == option

    async def configure_periodic(enabled, engineering):
        capture = runtime.capture
        telemetry = runtime.coordinator
        api = relay.api
        flow = hass.config_entries.options
        result = await flow.async_init(entry.entry_id)
        assert result["step_id"] == "init"
        options = {
            key: value
            for key, value in entry.options.items()
            if key
            in (
                "vbus_password",
                "keep_connected",
                "enable_dashboard",
                "show_engineering",
            )
        }
        options["periodic_vbus_performance_test"] = enabled
        options["show_engineering"] = engineering
        result = await flow.async_configure(result["flow_id"], options)
        assert result["type"] == "create_entry", result
        await hass.async_block_till_done()
        current = entry.runtime_data
        assert current is runtime and vbus_owner(current) is relay
        assert current.coordinator is telemetry and relay.api is api
        assert current.capture is capture and current.performance_test is test
        assert current.performance_test.periodic == enabled
        assert entry.options["show_engineering"] is engineering
        assert (
            registry.async_get_entity_id(
                "button", "deltasol", f"{entry.entry_id}_vbus_performance_test"
            )
            == button
        )
        return vbus_owner(current), current.performance_test

    # Assert the real native defaults before explicitly disabling recurrence
    # for the deterministic manual-only benchmark journey.
    if test.periodic:
        await configure_periodic(False, entry.options.get("show_engineering", False))
        async with asyncio.timeout(120):
            while test.active:
                await relay.async_refresh()
                if test.active:
                    await asyncio.sleep(0.1)

    with patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 0.05):
        try:
            async with asyncio.timeout(120):
                for uid in original:
                    await set_mode(uid, "Auto")
                await relay.async_refresh()
                assert relay.last_update_success
                assert not relay.data.incomplete
                assert not relay.data.failed_objects
                assert all(
                    cap.current_option == "Auto"
                    for cap in relay.data.known_relays.values()
                )
                # Prove native manual/periodic entry points and report
                # persistence with no HTTP timestamps. Independent actual
                # timing and concurrent traffic have an unaccelerated gate.
                telemetry = runtime.coordinator
                Peer.all_packet_timestamps = False
                Peer.packet_timestamp = Peer.snapshot_timestamp = None
                await telemetry.async_refresh()
                assert telemetry.http_timing_evidence(telemetry.data or {})[0] is None
                diagnostic = registry.async_get_entity_id(
                    "sensor", "deltasol", f"{entry.entry_id}_vbus_performance"
                )
                assert diagnostic
                initial = hass.states.get(diagnostic).attributes.get("latest")
                previous_finished = initial["finished_at"] if initial else None
                mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
                reads_before = Peer.reads
                trace = []
                assert Peer.cadence_trace is None
                Peer.cadence_trace = trace
                try:
                    await hass.services.async_call(
                        "button", "press", {"entity_id": button}, blocking=True
                    )
                    # Completion is a public entity report backed by actual
                    # correlated TCP replies. Do not query scheduler due(),
                    # active, pending flags or invoke its refresh method.
                    while True:
                        state = hass.states.get(diagnostic)
                        latest = state.attributes.get("latest")
                        if (
                            latest
                            and latest["finished_at"] != previous_finished
                            and state.state == "idle"
                        ):
                            break
                        await asyncio.sleep(0.1)
                finally:
                    Peer.cadence_trace = None
                    print(
                        "DEVELOPER_UNTIMED_CALIBRATION_WIRE "
                        + json.dumps(
                            {
                                "state": hass.states.get(diagnostic).state,
                                "public": dict(hass.states.get(diagnostic).attributes),
                                "released_grants": [
                                    {
                                        "grant": row["grant"],
                                        "reads": [i for _, i in row["read_indices"]],
                                    }
                                    for row in trace
                                    if row["end"] is not None
                                ],
                            },
                            default=str,
                        ),
                        flush=True,
                    )
                # At least 12 independently released grants and positive
                # scalar replies; the application's own sample count alone
                # is not proof of dispatch or completion.
                completed = [row for row in trace if row["end"] is not None]
                assert len(completed) >= 12, trace
                assert sum(len(row["read_responses"]) for row in completed) >= 87
                assert latest["status"] == "complete", latest
                assert latest["stages"].keys() == {"1", "4", "8", "16"}
                assert all(
                    stage["samples"] == stage["passed"] == 3
                    and stage["failed_sessions"] == stage["release_failures"] == 0
                    for stage in latest["stages"].values()
                ), latest
                # Retain exact sample/report validation for report contents;
                # it is not used to select, advance or await priority work.
                report = test.latest
                assert report["finished_at"] == latest["finished_at"]
                assert not telemetry.http_timing.active
                assert not telemetry.http_timing.requested
                assert report["status"] == "complete", report
                assert report["release_version"] == release_version, report
                assert report["maximum_verified_batch"] == 16, report
                diagnostic = registry.async_get_entity_id(
                    "sensor", "deltasol", f"{entry.entry_id}_vbus_performance"
                )
                assert diagnostic
                latest = hass.states.get(diagnostic).attributes["latest"]
                assert latest["release_version"] == release_version
                assert latest["maximum_verified_batch"] == 16
                assert [sample["requested"] for sample in report["samples"]] == (
                    [1] * 3 + [4] * 3 + [8] * 3 + [16] * 3
                )
                assert all(
                    sample["sessions"] == 1
                    and sample["verified"] == sample["requested"]
                    and sample["release_failures"] == 0
                    for sample in report["samples"]
                )
                assert Peer.reads - reads_before >= sum(
                    sample["requested"] for sample in report["samples"]
                )
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
                assert not telemetry.http_recovery_reason
                assert (
                    telemetry.update_interval.total_seconds()
                    >= telemetry.http_timing.minimum_interval
                )
                # A profile may now be valid independently of HTTP timing.
                effective = relay.api.parameter_timing()
                if effective.get("report"):
                    profile = test.measured_transport_profile(
                        relay.data,
                        effective["minimum_cooldown_seconds"],
                        effective["default_idle_seconds"],
                    )
                    assert profile and profile["report"] == effective["report"]
                assert test.latest is report and not test.active
                print(
                    "NATIVE_CONTRACT bounded read-only VBus performance PASS",
                    flush=True,
                )
            # Exercise the actual options flow without replacing either owner.
            # Only the isolated test's recurrence/recovery clock is accelerated.
            async with asyncio.timeout(120):
                engineering = entry.options.get("show_engineering", False)
                relay, test = await configure_periodic(True, not engineering)
                assert test.latest == report and not test.active
                assert test.next_due() > datetime.now(UTC)
                await relay.async_refresh()
                assert test.latest == report and not test.active
                if test.recovery_at is not None:
                    # An unverified completed workload has a required retry
                    # independent of the periodic preference. Accelerate that
                    # existing deadline in this isolated lifecycle test.
                    assert test.next_due() == test.recovery_at
                    assert not test.due(datetime.now(UTC))
                    test.recovery_at = datetime.now(UTC)
                with patch.object(test, "recurrence", timedelta(0)):
                    assert test.due(datetime.now(UTC))
                    while test.latest == report:
                        await relay.async_refresh()
                        if test.latest == report:
                            await asyncio.sleep(0.1)
                while test.active or test.requested:
                    await relay.async_refresh()
                    if test.active or test.requested:
                        await asyncio.sleep(0.1)
                repeated = test.latest
                previous_attempt = test.previous
                assert repeated["status"] == "complete", repeated
                assert repeated["maximum_verified_batch"] == 16
                assert previous_attempt and test.report()["comparable"]
                assert test.next_due() > datetime.now(UTC)
                pending_recovery = test.recovery_at
                relay, test = await configure_periodic(False, engineering)
                assert test.latest == repeated and test.previous == previous_attempt
                assert not test.due(datetime.now(UTC))
                assert test.recovery_at == pending_recovery
                if pending_recovery is not None:
                    assert test.due(pending_recovery)
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
                print(
                    "NATIVE_CONTRACT periodic VBus live options PASS",
                    flush=True,
                )
        finally:
            Peer.all_packet_timestamps = False
            Peer.packet_timestamp = None
            Peer.snapshot_timestamp = None
            await runtime.coordinator.async_refresh()
            for uid, mode in original.items():
                await set_mode(uid, mode)

        # One real reload tests both report persistence and the priority
        # of a retained manual override. A local peer change is not an HA
        # mutation, and the original physical fixture is restored below.
        original_wire_mode = Peer.extra_values[1977]
        startup_observations = []
        update = owner_type._async_update_data

        async def observe_startup(owner):
            snapshot = await update(owner)
            if owner is not relay and len(startup_observations) < 2:
                startup_observations.append(snapshot)
            return snapshot

        manual = registry.async_get_entity_id("select", "deltasol", MAIN_R1_UID)
        assert manual
        mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
        try:
            Peer.extra_values[1977] = 1  # R1 Min, selected locally on the peer
            make_relay_observations_due(relay)
            await relay.async_refresh()
            # A local peer change is observed by ordinary polling. The first
            # refresh can legitimately reconcile pending action dependencies.
            # Do not force additional refreshes or accept stale history.
            async with asyncio.timeout(30):
                while hass.states.get(manual).state != "Min":
                    await asyncio.sleep(0.1)
            assert relay.data.capabilities[MAIN_R1_UID].current_option == "Min"
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
            expected = {
                uid
                for uid, cap in relay.data.known_relays.items()
                if cap.current_option not in (None, "Auto")
            }
            assert MAIN_R1_UID in expected
            cohort = relay.data.capabilities.keys() | relay.data.configuration.keys()
            base_settings = {
                f"isolated-gateway_7112_{name}_configuration": Peer.settings[index]
                for name, index in (
                    ("TemperatureHysteresisSelector", 60),
                    ("AutoSommerWinterzeit", 56),
                )
            }
            assert base_settings.keys() <= cohort
            started = datetime.now(UTC)
            with patch.object(owner_type, "_async_update_data", new=observe_startup):
                assert await hass.config_entries.async_reload(entry.entry_id)
                await await_parameter_start(entry)
                current = entry.runtime_data
                assert current is not runtime
                assert len(startup_observations) == 2, startup_observations
                first, second = startup_observations
                assert set(first.capabilities) == expected, {
                    "expected_manual": sorted(expected),
                    "first_live_relays": sorted(first.capabilities),
                    "first_known_modes": {
                        uid: cap.current_option
                        for uid, cap in first.known_relays.items()
                    },
                    "history_restored": vbus_owner(current)._observations_restored,
                }
                assert not first.configuration
                assert all(first.last_observation(uid)[1] > started for uid in expected)
                for uid, raw in base_settings.items():
                    assert uid in second.configuration, (
                        uid,
                        sorted(second.configuration),
                    )
                    assert second.configuration[uid].raw == raw
                    assert second.last_observation(uid)[1] > started
                print(
                    "NATIVE_CONTRACT base settings after manual startup PASS",
                    flush=True,
                )
                assert current.performance_test.latest == repeated
                assert current.performance_test.previous == previous_attempt
                assert not current.performance_test.periodic
                assert (
                    registry.async_get_entity_id(
                        "sensor", "deltasol", f"{entry.entry_id}_vbus_performance"
                    )
                    == diagnostic
                )
                attributes = hass.states.get(diagnostic).attributes
                assert attributes["latest"]["release_version"] == release_version
                assert (
                    attributes["previous"]["finished_at"]
                    == previous_attempt["finished_at"]
                )
                assert not attributes["periodic"]
                assert (
                    registry.async_get_entity_id("select", "deltasol", MAIN_R1_UID)
                    == manual
                )
                await await_native_control_recovery(
                    vbus_owner(current), cohort, timeout=90
                )
                assert hass.states.get(manual).state == "Min"
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
                print(
                    "NATIVE_CONTRACT manual priority and VBus report reload PASS",
                    flush=True,
                )
        finally:
            Peer.extra_values[1977] = original_wire_mode
            current = vbus_owner(entry.runtime_data)
            make_relay_observations_due(current)
            await current.async_refresh()


async def paired_control_recovery(hass, entry, registry, cohort):
    """Measure the same read-only outage on the predecessor and candidate."""
    from datetime import UTC, datetime

    started = time.monotonic()
    runtime = entry.runtime_data
    telemetry = runtime.coordinator
    relay = vbus_owner(runtime)
    api = relay.api
    manual = registry.async_get_entity_id("select", "deltasol", MAIN_R1_UID)
    sibling = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
    assert manual and MAIN_R1_UID in cohort
    assert sibling
    assert cohort <= operational_ids(relay.data)
    # Independent exact fixture properties, not the integration's request
    # classifications or its live/retained planner. Both artifacts must
    # restore the same user-visible values and actually read the peer.
    preferences = {
        60: (
            registry.async_get_entity_id(
                "select",
                "deltasol",
                "isolated-gateway_7112_TemperatureHysteresisSelector_configuration",
            ),
            "°C",
            0,
        ),
        56: (
            registry.async_get_entity_id(
                "switch",
                "deltasol",
                "isolated-gateway_7112_AutoSommerWinterzeit_configuration",
            ),
            "on",
            1,
        ),
    }
    assert all(
        entity and Peer.settings[index] == raw
        for index, (entity, _, raw) in preferences.items()
    )
    preference_trace = []
    preference_names = {
        60: "TemperatureHysteresisSelector",
        56: "AutoSommerWinterzeit",
    }
    request_evidence = {
        "captured_at": None,
        "scopes": {},
        "preferences": {},
        "selected_kind": None,
        "cursor": None,
    }
    original_ordinary_requests = getattr(relay, "_ordinary_requests", None)
    original_ordinary_kind = getattr(relay, "_ordinary_kind", None)

    def observe_ordinary_requests(snapshot, *args, **kwargs):
        from custom_components.deltasol.configuration import is_operating_control

        requests = original_ordinary_requests(snapshot, *args, **kwargs)
        now = datetime.now(UTC)
        scopes = {}
        for kind, scope in requests.items():
            if scope is None:
                scopes[kind] = None
                continue
            scopes[kind] = {
                "name_count": len(scope.names),
                "names": sorted(scope.names)[:24],
                "static_names": sorted(scope.static_names)[:24],
                "relay_members": sorted(scope.relay_members)[:24],
                "object_count": len(scope.objects),
                "objects": [repr(item) for item in sorted(scope.objects, key=repr)[:8]],
                "rotate_inventory": scope.rotate_inventory,
                "hardware_only": scope.hardware_only,
            }
        preferences_state = {}
        for uid, capability in snapshot.known_settings.items():
            name = capability.setting.name
            if name not in preference_names.values():
                continue
            stamp = snapshot.observation_times.get(uid)
            if uid in snapshot.retained_settings and uid not in snapshot.configuration:
                stamp = snapshot.retained_settings[uid][1]
            valid_stamp = stamp is not None and stamp.tzinfo is not None
            interval = (
                relay._operational_refresh_interval()
                if is_operating_control(capability.setting)
                else relay.static_refresh_interval
            )
            due_at = stamp + interval if valid_stamp else None
            scope_kinds = [
                kind
                for kind, scope in requests.items()
                if scope is not None and name in scope.names
            ]
            preferences_state[name] = {
                "uid": uid,
                "operating_control": is_operating_control(capability.setting),
                "observed_at": stamp.isoformat() if stamp is not None else None,
                "age_seconds": (
                    round((now - stamp).total_seconds(), 3) if valid_stamp else None
                ),
                "due_at": due_at.isoformat() if due_at is not None else None,
                "due_in_seconds": (
                    round((due_at - now).total_seconds(), 3)
                    if due_at is not None
                    else None
                ),
                "current": uid in snapshot.configuration,
                "retained": uid in snapshot.retained_settings,
                "reason": snapshot.property_reasons.get(name),
                "offered_by": scope_kinds,
                "owners": repr(capability.owners),
                "active_owners": repr(capability.active_owners),
            }
        live = relay.telemetry.observed_inventory
        catalog = relay._configuration_catalog()
        contracts = (
            tuple(snapshot.profile.settings_for(snapshot.changeset, catalog))
            if snapshot.profile is not None
            else ()
        )
        controller_address = (
            snapshot.controller.address if snapshot.controller is not None else None
        )
        controller_serial = (
            snapshot.controller.serial if snapshot.controller is not None else None
        )
        retained_settings = {
            name: [
                {
                    "uid": uid,
                    "observed_at": stamp.isoformat() if stamp is not None else None,
                    "owner_address": capability.setting.owner_address,
                    "owners": repr(capability.owners),
                    "active_owners": repr(capability.active_owners),
                }
                for uid, (capability, stamp) in snapshot.retained_settings.items()
                if capability.setting.name == name
            ]
            for name in preference_names.values()
        }
        planner_state = {
            "profile": type(snapshot.profile).__name__ if snapshot.profile else None,
            "controller": {
                "address": controller_address,
                "serial": controller_serial,
            },
            "inventory": [
                {"address": device.address, "serial": device.serial} for device in live
            ],
            "physical_owner_addresses": sorted(
                device.address for device in live if device.serial == controller_serial
            ),
            "contracts": [
                {
                    "name": setting.name,
                    "index": setting.index,
                    "owner_address": setting.owner_address,
                    "object_key": setting.object_key(controller_address),
                }
                for setting in contracts
                if setting.name in preference_names.values()
            ],
            "retained_settings": retained_settings,
            "restoration_p3": sorted(
                snapshot.restoration_read_names(
                    first_attempt=True,
                    inventory=live,
                    catalog=catalog,
                    priority="P3",
                )
                & set(preference_names.values())
            ),
            "restoration_p3_unfiltered": sorted(
                snapshot.restoration_read_names(priority="P3")
                & set(preference_names.values())
            ),
            "failed_objects": sorted(map(repr, snapshot.failed_objects)),
            "inventory_pending": repr(snapshot.inventory_pending),
            "retry_counts": {
                name: snapshot.retry_counts.get(name, 0)
                for name in preference_names.values()
            },
            "property_reasons": {
                name: snapshot.property_reasons.get(name)
                for name in preference_names.values()
            },
        }
        request_evidence.update(
            {
                "captured_at": now.isoformat(),
                "scopes": scopes,
                "preferences": preferences_state,
                "planner_state": planner_state,
                "selected_kind": None,
                "cursor": None,
            }
        )
        return requests

    def observe_ordinary_kind(snapshot, *args, **kwargs):
        selected = original_ordinary_kind(snapshot, *args, **kwargs)
        cycle = relay._grant_cycle
        request_evidence["selected_kind"] = selected
        request_evidence["cursor"] = {
            "phase": cycle.phase,
            "positions": list(cycle.positions),
            "shared_wait_kind": (
                cycle.shared_wait[0] if cycle.shared_wait is not None else None
            ),
            "shared_wait_member_count": (
                len(cycle.shared_wait[1]) if cycle.shared_wait is not None else 0
            ),
        }
        return selected

    request_patches = []
    if callable(original_ordinary_requests):
        request_patches.append(
            patch.object(relay, "_ordinary_requests", new=observe_ordinary_requests)
        )
    if callable(original_ordinary_kind):
        request_patches.append(
            patch.object(relay, "_ordinary_kind", new=observe_ordinary_kind)
        )
    request_trace_started = False

    def start_request_trace():
        nonlocal request_trace_started
        if not request_trace_started:
            for request_patch in request_patches:
                request_patch.start()
            request_trace_started = bool(request_patches)

    def stop_request_trace():
        nonlocal request_trace_started
        if request_trace_started:
            for request_patch in reversed(request_patches):
                request_patch.stop()
            request_trace_started = False

    mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
    # A local controller change on the independent peer establishes a
    # confirmed manual mode in both artifacts without modifying write counts.
    original_mode = Peer.extra_values[1977]
    original_sibling = Peer.mode
    original_packets = (
        Peer.all_packet_timestamps,
        Peer.packet_timestamp,
        Peer.snapshot_timestamp,
    )
    batches = api.relay_discovery_batches
    armed = False
    fault_injections = None
    first_verified = None
    cohort_verified = None
    restore_started = None
    restore_stamp = None
    refresh = None

    def inject_faults(*args, **kwargs):
        nonlocal armed
        if not armed:
            armed = True
            Peer.drop_next_offer = True
            Peer.silent_offers = 1
            Peer.failed_release_sessions = 1
        return batches(*args, **kwargs)

    try:
        Peer.extra_values[1977] = 1  # independent R1 Min wire value
        Peer.mode = 2  # independent R4 Auto wire value
        observation_boundary = datetime.now(UTC)
        make_relay_observations_due(relay)
        await relay.async_refresh()
        await await_native_control_recovery(
            relay, {MAIN_R1_UID}, observed_after=observation_boundary
        )
        snapshot = relay.data
        manual_state = hass.states.get(manual)
        observed_at = snapshot.last_observation(MAIN_R1_UID)[1]
        assert (
            manual_state is not None
            and manual_state.state == "Min"
            and snapshot.capabilities[MAIN_R1_UID].value == 1
            and observed_at is not None
            and observed_at > observation_boundary
        ), {
            "state": manual_state.state if manual_state is not None else None,
            "capability": snapshot.capabilities.get(MAIN_R1_UID),
            "observed_at": observed_at.isoformat() if observed_at else None,
            "observation_boundary": observation_boundary.isoformat(),
            "peer_mode": Peer.extra_values[1977],
        }
        Peer.all_packet_timestamps = True
        Peer.packet_timestamp = int(time.time())
        Peer.snapshot_timestamp = Peer.packet_timestamp
        await telemetry.async_refresh()
        Peer.snapshot_timestamp += 55
        await telemetry.async_refresh()
        assert telemetry.last_update_success
        assert set(telemetry.data) == telemetry.stale_http_keys
        make_relay_observations_due(relay)
        await hass.async_add_executor_job(api.close_parameter_connection)
        before = api.parameter_transport_health()["failed_sessions"]
        stamp = datetime.now(UTC)
        started = time.monotonic()
        assert Peer.cadence_trace is None
        Peer.cadence_trace = preference_trace
        start_request_trace()
        # This is an observation window, not a production timeout or
        # a claim that the predecessor has to recover within it.
        window = 150
        last_progress = started
        with patch.object(api, "relay_discovery_batches", new=inject_faults):
            refresh = asyncio.create_task(relay.async_refresh())
            while time.monotonic() - started < window:
                assert entry.runtime_data is runtime, (
                    "Config entry reloaded during paired recovery"
                )
                health = api.parameter_transport_health()
                now = time.monotonic()
                if now - last_progress >= 15:
                    print(
                        "NATIVE_PAIRED_CONTROL_RECOVERY_PROGRESS "
                        + json.dumps(
                            {
                                "elapsed_seconds": round(now - started, 1),
                                "failed_sessions": health["failed_sessions"] - before,
                                "drop_next_offer": Peer.drop_next_offer,
                                "silent_offers": Peer.silent_offers,
                                "failed_release_sessions": (
                                    Peer.failed_release_sessions
                                ),
                                "last_update_success": relay.last_update_success,
                                "telemetry_update_success": (
                                    telemetry.last_update_success
                                ),
                                "physical_grants": health.get("physical_grants"),
                                "healthy_grants": health.get("healthy_physical_grants"),
                                "occupied_seconds": health.get(
                                    "occupied_grant_seconds"
                                ),
                                "load_wait_seconds": api.parameter_load_wait(),
                                "cooldown_seconds": (
                                    api.parameter_cooldown_remaining()
                                ),
                                "cohort_verified": cohort_verified,
                                "refresh_done": refresh.done(),
                                "ordinary_demand": request_evidence,
                            },
                            sort_keys=True,
                        ),
                        flush=True,
                    )
                    last_progress = now
                if (
                    health["failed_sessions"] >= before + 3
                    and relay.last_update_success
                    and telemetry.last_update_success
                    and not Peer.drop_next_offer
                    and Peer.silent_offers == 0
                    and Peer.failed_release_sessions == 0
                ):
                    snapshot = relay.data
                    verified = set()
                    for uid in cohort & operational_ids(snapshot):
                        observed = snapshot.last_observation(uid)[1]
                        if observed is not None and observed > stamp:
                            verified.add(uid)
                    if (
                        first_verified is None
                        and MAIN_R1_UID in verified
                        and hass.states.get(manual).state == "Min"
                    ):
                        first_verified = time.monotonic() - started
                    if first_verified is not None and cohort <= verified:
                        cohort_verified = time.monotonic() - started
                        break
                await asyncio.sleep(0.1)
        assert armed
        fault_injections = {
            "drop_next_offer_consumed": not Peer.drop_next_offer,
            "silent_offer_consumed": Peer.silent_offers == 0,
            "failed_release_consumed": Peer.failed_release_sessions == 0,
        }
        assert all(fault_injections.values()), fault_injections
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        result = {
            "window_seconds": window,
            "first_verified_seconds": first_verified,
            "cohort_verified_seconds": cohort_verified,
            "failed_sessions": (
                api.parameter_transport_health()["failed_sessions"] - before
            ),
            "cohort": sorted(cohort),
        }
    finally:
        fault_state = {
            "drop_next_offer": Peer.drop_next_offer,
            "silent_offers": Peer.silent_offers,
            "failed_release_sessions": Peer.failed_release_sessions,
        }
        Peer.drop_next_offer = False
        Peer.silent_offers = 0
        Peer.failed_release_sessions = 0
        try:
            if refresh is not None:
                print(
                    "NATIVE_PAIRED_CONTROL_RECOVERY_DRAIN_START "
                    + json.dumps(
                        {
                            "elapsed_seconds": round(time.monotonic() - started, 1),
                            "refresh_done": refresh.done(),
                            **fault_state,
                        },
                        sort_keys=True,
                    ),
                    flush=True,
                )
                await refresh
                print(
                    "NATIVE_PAIRED_CONTROL_RECOVERY_DRAIN_COMPLETE "
                    + json.dumps(
                        {
                            "elapsed_seconds": round(time.monotonic() - started, 1),
                            "refresh_done": refresh.done(),
                            "last_update_success": relay.last_update_success,
                        },
                        sort_keys=True,
                    ),
                    flush=True,
                )
            Peer.extra_values[1977] = original_mode
            Peer.mode = original_sibling
            restore_started = time.monotonic()
            restore_stamp = datetime.now(UTC)
            (
                Peer.all_packet_timestamps,
                Peer.packet_timestamp,
                Peer.snapshot_timestamp,
            ) = original_packets
            print(
                "NATIVE_PAIRED_CONTROL_RECOVERY_TELEMETRY_RESTORE_START",
                flush=True,
            )
            await telemetry.async_refresh()
            print(
                "NATIVE_PAIRED_CONTROL_RECOVERY_TELEMETRY_RESTORE_COMPLETE",
                flush=True,
            )
            make_relay_observations_due(relay)
            print(
                "NATIVE_PAIRED_CONTROL_RECOVERY_RELAY_RESTORE_START",
                flush=True,
            )
            await relay.async_refresh()
            print(
                "NATIVE_PAIRED_CONTROL_RECOVERY_RELAY_RESTORE_COMPLETE "
                + json.dumps(
                    {
                        "last_update_success": relay.last_update_success,
                        "elapsed_seconds": round(time.monotonic() - started, 1),
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
            assert relay.last_update_success
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
        finally:
            Peer.cadence_trace = None
            stop_request_trace()

    # The operating cohort's first recovery ends its latency measurement,
    # not the independent whole-inventory recovery contract. Observe the
    # same native values autonomously, within 90s of the original fault
    # (not an additional timeout). No refresh or priority flags in this wait.
    assert Peer.cadence_trace is None
    Peer.cadence_trace = preference_trace
    start_request_trace()
    last_progress = time.monotonic()
    try:
        while True:
            assert entry.runtime_data is runtime
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
            verified_preferences = {
                index
                for row in preference_trace
                if row["end"] is not None and row["start"] >= started
                for index, value, refused in row["read_responses"]
                if index in preferences
                and not refused
                and value == preferences[index][2]
            }
            states = {
                index: getattr(hass.states.get(entity), "state", None)
                for index, (entity, _, _) in preferences.items()
            }
            select_state = hass.states.get(sibling)
            select_capability = relay.data.capabilities.get(SELECT_UID)
            select_observation = (
                relay.data.last_observation(SELECT_UID)[1]
                if SELECT_UID in relay.data.known_relays
                else None
            )
            expected_select_mode = {0: "Off", 2: "Auto", 4: "On"}.get(original_sibling)
            select_wire_verified = any(
                row["end"] is not None
                and row["start"] >= restore_started
                and any(
                    index == RELAY and not refused and value == original_sibling
                    for index, value, refused in row["read_responses"]
                )
                for row in preference_trace
            )
            elapsed = time.monotonic() - started
            now = time.monotonic()
            if now - last_progress >= 15:
                print(
                    "NATIVE_PAIRED_CONTROL_RESTORATION_PROGRESS "
                    + json.dumps(
                        {
                            "elapsed_seconds": round(elapsed, 1),
                            "preferences_verified": sorted(verified_preferences),
                            "preference_states": states,
                            "select_wire_verified": select_wire_verified,
                            "recent_grants": [
                                {
                                    "grant": row["grant"],
                                    "start_seconds": round(row["start"] - started, 3),
                                    "duration_seconds": (
                                        round(row["end"] - row["start"], 3)
                                        if row["end"] is not None
                                        else None
                                    ),
                                    "lookup_count": len(row["lookup_hashes"]),
                                    "read_count": len(row["read_indices"]),
                                    "read_indices": sorted(
                                        {index for _, index in row["read_indices"]}
                                    )[:40],
                                    "responses": row["read_responses"][:40],
                                }
                                for row in preference_trace[-8:]
                            ],
                            "select_observed_at": (
                                select_observation.isoformat()
                                if select_observation is not None
                                else None
                            ),
                            "physical_grants": len(preference_trace),
                            "load_wait_seconds": api.parameter_load_wait(),
                            "cooldown_seconds": (api.parameter_cooldown_remaining()),
                            "ordinary_demand": request_evidence,
                        },
                        sort_keys=True,
                    ),
                    flush=True,
                )
                last_progress = now
            assert elapsed <= 90, {
                "elapsed_seconds": elapsed,
                "preferences": states,
                "peer_verified_indices": sorted(verified_preferences),
                "preference_wire_responses": {
                    index: [
                        {
                            "grant": row["grant"],
                            "start_seconds": round(row["start"] - started, 3),
                            "duration_seconds": (
                                round(row["end"] - row["start"], 3)
                                if row["end"] is not None
                                else None
                            ),
                            "value": value,
                            "refused": refused,
                        }
                        for row in preference_trace
                        for response_index, value, refused in row["read_responses"]
                        if response_index == index
                    ]
                    for index in preferences
                },
                "fault_injections": fault_injections,
                "grant_count": len(preference_trace),
                "load_wait_seconds": api.parameter_load_wait(),
                "cooldown_seconds": api.parameter_cooldown_remaining(),
                "select_state": (
                    select_state.state if select_state is not None else None
                ),
                "select_readback": select_wire_verified,
                "select_observed_at": select_observation,
                "ordinary_demand": request_evidence,
            }
            if (
                verified_preferences == preferences.keys()
                and all(
                    states[index] == expected
                    for index, (_, expected, _) in preferences.items()
                )
                and (
                    select_wire_verified
                    and select_observation is not None
                    and restore_stamp is not None
                    and select_observation > restore_stamp
                    and select_capability is not None
                    and select_capability.current_option == expected_select_mode
                    and select_state is not None
                    and select_state.state == expected_select_mode
                )
            ):
                result["preferences_verified_seconds"] = elapsed
                result["select_verified_seconds"] = elapsed
                break
            await asyncio.sleep(0.1)
    finally:
        Peer.cadence_trace = None
        stop_request_trace()
    return result


def require_stale_module_admission(hass, entity_id, relay, uid):
    """HA omits extra attributes for unavailable entities; verify native admission."""
    state = hass.states.get(entity_id)
    assert state is not None and state.state == "unavailable", state
    cap = relay.data.known_relays[uid]
    assert cap.registration_source == "activation_and_observed_module", cap
    assert relay.telemetry.last_update_success
    assert not relay.telemetry.has_action_identity(cap), cap
    assert relay.command_binding(uid) is None, state


async def native_priority_control_recovery(hass, entry, registry, uid):
    """One native relay family: override, loss, verified recovery and action."""
    assert uid in (MAIN_R1_UID, EM_UID)
    from datetime import UTC, datetime

    from custom_components.deltasol.parameters import SESSION_FAILURE_GAPS

    runtime = entry.runtime_data
    telemetry = runtime.coordinator
    relay = vbus_owner(runtime)
    api = relay.api
    sibling = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
    assert sibling
    previous_sibling = hass.states.get(sibling).state
    http = registry.async_get_entity_id(
        "sensor", "deltasol", f"{entry.entry_id}_http_communication"
    )
    assert http
    minimum = entry.options.get("scan_interval", entry.data.get("scan_interval", 0))

    def verify_cadence():
        assert entry.runtime_data is runtime
        assert runtime.coordinator is telemetry
        evidence = verify_healthy_http_policy(telemetry, hass.states.get(http), minimum)
        print(
            "NATIVE_CONTRACT independent HTTP cadence " + json.dumps(evidence),
            flush=True,
        )

    async def set_mode(entity, option):
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": entity, "option": option},
            blocking=True,
        )
        assert hass.states.get(entity).state == option

    if previous_sibling != "Auto":
        await set_mode(sibling, "Auto")

    async def recover(uid):
        manual = registry.async_get_entity_id("select", "deltasol", uid)
        assert manual
        previous_manual = hass.states.get(manual).state
        assert previous_manual != "unavailable"
        await set_mode(manual, "Min")
        # The verified relay action queues separate read-only dependencies.
        # Observe their actual autonomous completion, as in the pump-control
        # journey. A single explicit refresh is not a completion boundary.
        # Inject the relay fault only after the priority read debt is empty.
        prepared_mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
        await await_native_control_recovery(relay, timeout=30, require_idle=True)
        assert entry.runtime_data is runtime
        assert hass.states.get(manual).state == "Min"
        assert (Peer.writes, Peer.saves, Peer.bulk_saves) == prepared_mutations
        assert relay.last_update_success and not relay._control_recovery
        assert not relay._pending_names and not relay._pending_weekly_owners
        cohort = operational_ids(relay.data)
        assert {uid, SELECT_UID} <= cohort
        expected = frozenset(
            key
            for key, cap in relay.data.known_relays.items()
            if cap.current_option not in (None, "Auto")
        )
        assert uid in expected
        mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
        batches = api.relay_discovery_batches
        scopes = []
        armed = False
        original_packet = Peer.packet_timestamp
        original_snapshot = Peer.snapshot_timestamp
        original_module_packet = Peer.module_packet_timestamp
        direct_presence = (
            relay.data.known_relays[uid].registration_source
            == "activation_and_observed_module"
        )
        assert direct_presence == (uid == EM_UID), (
            uid,
            relay.data.known_relays[uid],
            Peer.presence_lookup,
        )
        failure_count = 3 if uid == MAIN_R1_UID else 2

        async def renew_direct_module():
            # Only the existing independent EM packet renews. Controller
            # measurements and global post-write renewal remain held.
            packet = Peer.packet_timestamp
            Peer.snapshot_timestamp += 1
            Peer.module_packet_timestamp = Peer.snapshot_timestamp
            await telemetry.async_refresh()
            assert Peer.packet_timestamp == packet
            assert telemetry.last_update_success
            assert telemetry.stale_http_keys
            current = relay.data.capabilities[uid]
            assert current.registration_source == "activation_and_observed_module"
            assert telemetry.has_action_identity(current)
            assert set(telemetry.action_telemetry) <= set(
                telemetry.observed_inventory[current.device]
            )

        def recovery_evidence():
            cap = relay.data.capabilities.get(uid) if relay.data else None
            return {
                "uid": uid,
                "native": str(hass.states.get(manual)),
                "readback": str(cap),
                "registration_lookup": Peer.presence_lookup,
                "packet": Peer.packet_timestamp,
                "snapshot": Peer.snapshot_timestamp,
                "module_packet": Peer.module_packet_timestamp,
                "pending_relays": sorted(relay._pending_relay_recovery),
                "last_exception": repr(relay.last_exception),
                "transport": api.parameter_transport_health(),
                "scopes": [str(scope) for scope in scopes],
            }

        def observe_batches(*args, **kwargs):
            nonlocal armed
            scope = args[4] if len(args) > 4 else None
            if not armed:
                if scope is not None and not scope.relays:
                    return batches(*args, **kwargs)
                armed = True
                Peer.failed_release_sessions = 1
            scopes.append(scope)
            return batches(*args, **kwargs)

        try:
            Peer.all_packet_timestamps = True
            Peer.packet_timestamp = int(time.time())
            Peer.snapshot_timestamp = Peer.packet_timestamp
            await telemetry.async_refresh()
            Peer.snapshot_timestamp += 55
            await telemetry.async_refresh()
            assert telemetry.last_update_success
            assert set(telemetry.data) == telemetry.stale_http_keys
            verify_cadence()
            if direct_presence:
                require_stale_module_admission(hass, manual, relay, uid)
            await hass.async_add_executor_job(api.close_parameter_connection)
            baseline = api.parameter_transport_health()
            before = baseline["failed_sessions"]
            stamp = datetime.now(UTC)
            started = time.monotonic()
            with (
                patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 1.5),
                patch.object(api, "relay_discovery_batches", new=observe_batches),
            ):
                # Age the observations after the asynchronous connection close,
                # inside the injected read boundary. A budget-deferred turn
                # must not be mistaken for an attempted failing grant.
                async with asyncio.timeout(30):
                    while True:
                        make_relay_observations_due(relay)
                        await relay.async_refresh()
                        health = api.parameter_transport_health()
                        if armed and health["failed_sessions"] != before:
                            break
                        assert health["failed_sessions"] == before, (
                            armed,
                            recovery_evidence(),
                        )
                        assert relay.last_update_success, recovery_evidence()
                        await asyncio.sleep(0.1)
                # The first failure returns control to the scheduler; no
                # exhausted three-attempt background plan.
                assert armed and health["failed_sessions"] == before + 1, (
                    armed,
                    before,
                    recovery_evidence(),
                )
                assert not relay.last_update_success, (scopes, health)
                assert hass.states.get(manual).state == "unavailable", (
                    hass.states.get(manual),
                    health,
                )
                assert hass.states.get(sibling).state == "unavailable", (
                    hass.states.get(sibling),
                    health,
                )
                assert (
                    relay.update_interval.total_seconds()
                    <= max(1, health["cooldown_seconds"]) + 1
                )
                Peer.drop_next_offer = True
                if failure_count == 3:
                    Peer.silent_offers = 1
                deadline = (
                    asyncio.get_running_loop().time()
                    + 90
                    - (time.monotonic() - started)
                )
                try:
                    async with asyncio.timeout_at(deadline):
                        while True:
                            assert entry.runtime_data is runtime, (
                                "Config entry reloaded during manual recovery"
                            )
                            if direct_presence:
                                # Read-only recovery is allowed with cached
                                # measurements. Native command admission is
                                # separately blocked by missing direct presence.
                                cap = relay.data.capabilities.get(uid)
                                observed = relay.data.last_observation(uid)[1]
                                if (
                                    relay.last_update_success
                                    and cap
                                    and cap.current_option == "Min"
                                    and observed is not None
                                    and observed > stamp
                                ):
                                    break
                            elif hass.states.get(manual).state == "Min":
                                break
                            await asyncio.sleep(0.05)
                except TimeoutError as error:
                    raise AssertionError(
                        "Priority VBus readback did not recover",
                        recovery_evidence(),
                    ) from error
                assert entry.runtime_data is runtime
                observed = relay.data.last_observation(uid)[1]
                assert observed is not None and observed > stamp
                first_control = time.monotonic() - started
                # Read the completed counters at the first positive readback,
                # before a separate direct module presence renewal.
                health = api.parameter_transport_health()
                failures = Counter(health["failure_counts"]) - Counter(
                    baseline["failure_counts"]
                )
                expected_failures = {
                    "bus_acquisition": 1,
                    "release_unconfirmed": 1,
                }
                if failure_count == 3:
                    expected_failures = {
                        "bus_acquisition": 2,
                        "release_unconfirmed": 1,
                    }
                remaining_faults = (
                    Peer.drop_next_offer,
                    Peer.silent_offers,
                    Peer.failed_release_sessions,
                )
                assert (
                    health["failed_sessions"] == before + failure_count
                    and failures == expected_failures
                    and remaining_faults == (False, 0, 0)
                ), (
                    f"{uid}: expected {expected_failures}, actual {dict(failures)}, "
                    f"sessions={health['failed_sessions'] - before}, "
                    f"remaining_peer_faults={remaining_faults}, "
                    f"last_failure={health['last_failure']}, "
                    f"first_control={first_control:.2f}s, scopes={scopes}"
                )
                last_fault = datetime.fromisoformat(
                    health["last_failure"]["observed_at"]
                )
                last_cooldown = SESSION_FAILURE_GAPS[failure_count - 1]
                assert (
                    datetime.now(UTC) - last_fault
                ).total_seconds() <= last_cooldown + 5
                # A released priority read restores the channel. The sibling
                # may regain its stable binding, not its unverified Auto value.
                require_unresolved_relay_mode(hass, sibling, "Auto", before=stamp)
                assert all(
                    scope and scope.recovery_relays == expected for scope in scopes[1:]
                ), scopes
                # Both exact VBus readback and the independent presence
                # required by activation-only registration must be proven.
                # Never turn the stale-only negative case into live authority.
                if direct_presence:
                    require_stale_module_admission(hass, manual, relay, uid)
                    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
                    try:
                        async with asyncio.timeout_at(deadline):
                            await renew_direct_module()
                            while hass.states.get(manual).state != "Min":
                                await asyncio.sleep(0.05)
                    except TimeoutError as error:
                        raise AssertionError(
                            "Native mode did not recover after direct module renewal",
                            recovery_evidence(),
                        ) from error
                    assert entry.runtime_data is runtime
                # A retained identity or historical Min alone is insufficient.
                native = hass.states.get(manual)
                assert native.state == "Min", native
                assert native.attributes["command_identity_current"], native
                assert (
                    datetime.fromisoformat(native.attributes["last_observed_at"])
                    > stamp
                ), (native, stamp)
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
                async with asyncio.timeout(90):
                    while (
                        not relay.last_update_success
                        or not cohort <= operational_ids(relay.data)
                        or relay._control_recovery
                    ):
                        assert entry.runtime_data is runtime, (
                            "Config entry reloaded during control cohort recovery"
                        )
                        await asyncio.sleep(0.1)
                assert entry.runtime_data is runtime
                assert any(
                    scope and scope.control_recovery and not scope.rotate_inventory
                    for scope in scopes
                )
                cohort_ready = time.monotonic() - started
                native_sibling = hass.states.get(sibling)
                assert native_sibling.state == "Auto", native_sibling
                assert (
                    datetime.fromisoformat(
                        native_sibling.attributes["last_observed_at"]
                    )
                    > stamp
                ), (native_sibling, stamp)
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
                # Prove the recovered binding can perform an explicit
                # Auto with unchanged HTTP packet evidence. Keep the
                # autonomous recovery/no-replay gate above separate.
                if direct_presence:
                    await renew_direct_module()
                    assert hass.states.get(manual).state == "Min"
                    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
                packet_before = Peer.packet_timestamp
                Peer.post_write_renewal = {
                    "mutations": mutations,
                    "waiting": False,
                    "cached": 0,
                    "renewed": 0,
                    "hold": True,
                }
                await set_mode(manual, "Auto")
                auto_complete = time.monotonic() - started
                assert Peer.post_write_renewal["renewed"] == 0
                assert Peer.packet_timestamp == packet_before
                assert Peer.writes == mutations[0] + 1
                Peer.module_packet_timestamp = None
                Peer.post_write_renewal["hold"] = False
                await await_post_write_renewal(
                    relay, packet_before, require_current=True
                )
                assert Peer.post_write_renewal["renewed"] > 0
                assert Peer.packet_timestamp > packet_before
                assert Peer.writes == mutations[0] + 1
                assert not telemetry.stale_http_keys, {
                    "stale_keys": sorted(telemetry.stale_http_keys),
                    "packet": Peer.packet_timestamp,
                    "snapshot": Peer.snapshot_timestamp,
                    "module_packet": Peer.module_packet_timestamp,
                    "post_write_status": relay.post_write_status,
                }
                verify_cadence()
                print(
                    "NATIVE_CONTRACT priority control recovery PASS "
                    f"uid={uid} failures={failure_count} "
                    f"first={first_control:.2f}s "
                    f"cohort_ready={cohort_ready:.2f}s "
                    f"auto_action={auto_complete - cohort_ready:.2f}s "
                    f"http_and_refresh={time.monotonic() - started - auto_complete:.2f}s "
                    f"command_ready={time.monotonic() - started:.2f}s",
                    flush=True,
                )
        finally:
            Peer.post_write_renewal = None
            Peer.drop_next_offer = False
            Peer.silent_offers = 0
            Peer.failed_release_sessions = 0
            Peer.all_packet_timestamps = False
            Peer.packet_timestamp = original_packet
            Peer.snapshot_timestamp = original_snapshot
            Peer.module_packet_timestamp = original_module_packet
            await telemetry.async_refresh()
        await set_mode(manual, previous_manual)
        await relay.async_refresh()

    await recover(uid)
    await set_mode(sibling, previous_sibling)


async def sustained_discovery_recovery(hass, entry, button):
    """Real HTTP outage after a committed batch; resume without another press."""
    runtime = entry.runtime_data
    relay = vbus_owner(runtime)
    second_batch = asyncio.Event()
    outage_ready = asyncio.Event()
    capped_recovery = asyncio.Event()
    original_read = relay.async_read_configuration_batch
    writes = (Peer.writes, Peer.saves)

    async def read_after_outage(capture, names):
        if capture.offset == 1 and not outage_ready.is_set():
            second_batch.set()
            await outage_ready.wait()
        return await original_read(capture, names)

    def observe():
        capture = runtime.capture
        if capture.status == "recovering" and capture.consecutive_failures >= 3:
            capped_recovery.set()

    runtime.capture_listeners.add(observe)
    try:
        with (
            patch.object(relay, "async_read_configuration_batch", read_after_outage),
            patch("custom_components.deltasol.discovery.BATCH_SIZE", 1),
            patch("custom_components.deltasol.discovery.RETRY_DELAYS", (0.1, 0.2)),
        ):
            async with asyncio.timeout(60):
                await hass.services.async_call(
                    "button", "press", {"entity_id": button}, blocking=True
                )
                await second_batch.wait()
                capture = runtime.capture
                marker = capture.started_at
                assert capture.offset == 1
                Peer.deny_http = True
                await runtime.coordinator.async_refresh()
                assert not runtime.coordinator.last_update_success
                outage_ready.set()
                await capped_recovery.wait()
                assert capture.offset == 1
                assert capture.status == "recovering"
                assert capture.retry_count >= 3
                assert capture.retry_in_seconds == 0.2
                assert not runtime.capture_task.done()
                assert (Peer.writes, Peer.saves) == writes
                # No button press, reload, new capture or runtime injection.
                Peer.deny_http = False
                await runtime.coordinator.async_refresh()
                assert runtime.coordinator.last_update_success
                await runtime.capture_task
                assert runtime.capture is capture
                assert capture.started_at == marker
                assert capture.status == "complete" and capture.offset == 3
                assert capture.consecutive_failures == 0
                assert capture.retry_count >= 3
                assert capture.error is None
                assert relay.last_update_success
                assert (Peer.writes, Peer.saves) == writes
    finally:
        Peer.deny_http = False
        outage_ready.set()
        runtime.capture_listeners.discard(observe)
    print("DEVELOPER_VBUS sustained discovery auto-recovery PASS", flush=True)


async def native_naming_continuity(hass, entry, registry, sensor, power):
    """DS-UX-05: native names follow HA locale; user settings and IDs survive."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    devices = dr.async_get(hass)
    sensor_row = registry.async_get(sensor)
    power_row = registry.async_get(power)
    device_id = sensor_row.device_id
    device = devices.async_get(device_id)
    original_language = hass.config.language
    original_name = sensor_row.name
    original_device_name = device.name_by_user
    assert sensor_row.original_name == "Temperature 1"
    assert power_row.original_name == "Power"
    assert power_row.name is None
    before = (Peer.sessions, Peer.writes, Peer.saves, Peer.bulk_saves)

    async def locale(language, channel_name, power_name):
        await hass.config.async_update(language=language)
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        for row in (sensor_row, power_row):
            assert (
                registry.async_get_entity_id("sensor", "deltasol", row.unique_id)
                == row.entity_id
            )
            assert registry.async_get(row.entity_id).device_id == row.device_id
        assert registry.async_get(sensor).original_name == channel_name
        assert registry.async_get(power).original_name == power_name
        assert registry.async_get(sensor).name == "Owner temperature"
        assert registry.async_get(power).name is None
        assert devices.async_get(device_id).name_by_user == "Owner controller"
        # HA 2026.11 composes device and custom entity name; HA 2025.5
        # uses the custom entity name directly. Keep each native contract.
        friendly_name = (
            "Owner controller Owner temperature"
            if hasattr(er, "async_get_legacy_friendly_name")
            else "Owner temperature"
        )
        assert hass.states.get(sensor).attributes["friendly_name"] == friendly_name
        assert float(hass.states.get(sensor).state) == 42
        assert float(hass.states.get(power).state) == 1000

    try:
        registry.async_update_entity(sensor, name="Owner temperature")
        devices.async_update_device(device_id, name_by_user="Owner controller")
        for language, channel_name, power_name in (
            ("nl", "Temperatuur 1", "Vermogen"),
            ("fr", "Température 1", "Puissance"),
            ("de", "Temperatur 1", "Leistung"),
            ("it", "Temperatura 1", "Potenza"),
            ("en", "Temperature 1", "Power"),
        ):
            await locale(language, channel_name, power_name)
        assert (Peer.sessions, Peer.writes, Peer.saves, Peer.bulk_saves) == before
    finally:
        registry.async_update_entity(sensor, name=original_name)
        devices.async_update_device(device_id, name_by_user=original_device_name)
        await hass.config.async_update(language=original_language)
        await hass.async_block_till_done()
    print("NATIVE_CONTRACT DS-UX-05 locale and identity continuity PASS", flush=True)


def performance_counters():
    return {
        "grants": Peer.grants,
        "connections": Peer.sessions,
        "lookups": Peer.lookups,
        "reads": Peer.reads,
    }


def performance_delta(before, started):
    return {
        "seconds": time.monotonic() - started,
        **{
            name: value - before[name] for name, value in performance_counters().items()
        },
    }


def archive_wire_summary(trace, started, finished):
    """Report observed request repetition, not presumed redundant reads."""
    lookup_names = {}
    for name in sorted(qualification_fixture_names()):
        lookup_names.setdefault(semantic_hash(name), []).append(name)

    def repeated(field):
        totals = Counter()
        grants = Counter()
        within_grant = Counter()
        for row in trace:
            counts = Counter(value for stamp, value in row[field] if stamp <= finished)
            totals.update(counts)
            grants.update(counts.keys())
            within_grant.update(
                {value: count - 1 for value, count in counts.items() if count > 1}
            )
        return [
            {
                "wire_id": value,
                "requests": count,
                "grants": grants[value],
                "within_grant_repeats": within_grant[value],
                **(
                    {"fixture_names": lookup_names.get(value, [])}
                    if field == "lookup_hashes"
                    else {}
                ),
            }
            for value, count in totals.most_common(20)
            if count > 1
        ]

    completed = [
        row for row in trace if row["end"] is not None and row["end"] <= finished
    ]
    completed.sort(key=lambda row: row["start"])
    trace.sort(key=lambda row: row["start"])
    read_responses = [
        response for row in completed for response in row["read_responses"]
    ]
    refused_read_indices = Counter(
        index for index, _, refused in read_responses if refused
    )
    unfinished = [
        row for row in trace if row["end"] is None and row["start"] <= finished
    ]
    occupied = [
        row["end"] - row["start"] for row in completed if row["end"] >= row["start"]
    ]
    intergrant_gaps = [
        max(0.0, current["start"] - previous["end"])
        for previous, current in pairwise(trace)
        if previous["end"] is not None
    ]
    pre_first_grant = (
        max(0.0, trace[0]["start"] - started) if trace else max(0.0, finished - started)
    )
    post_last_grant = (
        max(0.0, finished - trace[-1]["end"])
        if trace and trace[-1]["end"] is not None
        else 0.0
    )
    unfinished_grant_seconds = sum(
        max(0.0, finished - row["start"]) for row in unfinished
    )
    return {
        "traced_grants": len(trace),
        "completed_grants": len(completed),
        "unfinished_grants": len(unfinished),
        "unfinished_grant_elapsed_seconds": round(unfinished_grant_seconds, 3),
        "unfinished_grant_requests": [
            {
                "grant": row["grant"],
                "lookup_ids": [
                    value for stamp, value in row["lookup_hashes"] if stamp <= finished
                ],
                "read_indices": [
                    index for stamp, index in row["read_indices"] if stamp <= finished
                ],
            }
            for row in unfinished
        ],
        "wire_lookup_requests": sum(
            sum(stamp <= finished for stamp, _ in row["lookup_hashes"]) for row in trace
        ),
        "wire_read_requests": sum(
            sum(stamp <= finished for stamp, _ in row["read_indices"]) for row in trace
        ),
        "wire_read_responses": len(read_responses),
        "wire_read_refusals": sum(refused_read_indices.values()),
        "wire_refused_read_indices": [
            {"index": index, "refusals": count}
            for index, count in refused_read_indices.most_common(20)
        ],
        "peer_occupied_seconds": round(sum(occupied), 3),
        "mean_completed_grant_seconds": round(
            sum(occupied) / len(occupied) if occupied else 0, 4
        ),
        "max_completed_grant_seconds": round(max(occupied, default=0), 4),
        "pre_first_grant_seconds": round(pre_first_grant, 3),
        "intergrant_idle_seconds": round(sum(intergrant_gaps), 3),
        "mean_intergrant_idle_seconds": round(
            sum(intergrant_gaps) / len(intergrant_gaps) if intergrant_gaps else 0, 4
        ),
        "max_intergrant_idle_seconds": round(max(intergrant_gaps, default=0), 4),
        "post_last_grant_seconds": round(post_last_grant, 3),
        "repeated_lookups": repeated("lookup_hashes"),
        "repeated_scalar_reads": repeated("read_indices"),
    }


def recorder_archive_observations(
    path, entity_ids, started, finished, diagnostic_keys=None, diagnostic_started=None
):
    """Measure actual recorded rows; linked JSON bytes are not disk allocation."""
    import sqlite3
    from contextlib import closing

    if not path.is_file():
        return {"status": "unavailable", "reason": "sqlite_database_missing"}
    diagnostics = {}
    try:
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            rows = db.execute(
                """
                SELECT m.entity_id, s.attributes_id, COUNT(*),
                       COALESCE(LENGTH(CAST(a.shared_attrs AS BLOB)), 0)
                FROM states AS s
                JOIN states_meta AS m ON m.metadata_id = s.metadata_id
                LEFT JOIN state_attributes AS a ON a.attributes_id = s.attributes_id
                WHERE s.last_updated_ts >= ? AND s.last_updated_ts <= ?
                GROUP BY m.entity_id, s.attributes_id
                """,
                (started, finished),
            ).fetchall()
            for entity_id, key in (diagnostic_keys or {}).items():
                count, archived = db.execute(
                    """
                    SELECT COUNT(*),
                           COALESCE(SUM(json_type(a.shared_attrs, ?) IS NOT NULL), 0)
                    FROM states AS s
                    JOIN states_meta AS m ON m.metadata_id = s.metadata_id
                    LEFT JOIN state_attributes AS a ON a.attributes_id = s.attributes_id
                    WHERE m.entity_id = ?
                      AND s.last_updated_ts >= ? AND s.last_updated_ts <= ?
                    """,
                    (
                        "$." + key,
                        entity_id,
                        started if diagnostic_started is None else diagnostic_started,
                        finished,
                    ),
                ).fetchone()
                diagnostics[key] = {
                    "state_rows": count,
                    "rows_with_excluded_key": archived,
                }
    except sqlite3.Error as error:
        return {"status": "unavailable", "reason": type(error).__name__}
    entities = {}
    attributes = {}
    for entity_id, attribute_id, count, size in rows:
        if entity_id not in entity_ids:
            continue
        row = entities.setdefault(
            entity_id,
            {
                "state_rows": 0,
                "distinct_attribute_ids": 0,
                "linked_attribute_bytes": 0,
                "unique_attribute_payload_bytes": 0,
            },
        )
        row["state_rows"] += count
        row["linked_attribute_bytes"] += count * size
        if attribute_id is not None:
            row["distinct_attribute_ids"] += 1
            row["unique_attribute_payload_bytes"] += size
            attributes[attribute_id] = size
    return {
        "status": "measured",
        "registered_entities": len(entity_ids),
        "state_rows": sum(row["state_rows"] for row in entities.values()),
        "linked_attribute_bytes": sum(
            row["linked_attribute_bytes"] for row in entities.values()
        ),
        # One shared attribute ID may be linked from several entity histories.
        # Neither unique nor linked payload bytes measure allocated disk pages
        # or prove when the shared record was originally created.
        "distinct_attribute_ids": len(attributes),
        "unique_attribute_payload_bytes": sum(attributes.values()),
        "entities": entities,
        "diagnostic_keys": diagnostics,
    }


async def native_archive_recorder(
    hass, entry, registry, directory, started, finished, *, diagnostic_started=None
):
    """Observe the real HA Recorder after the archive, outside its timing."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.helpers import entity_registry as er

    await get_instance(hass).async_block_till_done()
    entity_ids = {
        row.entity_id
        for row in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    diagnostic_keys = {}
    live = {}
    for suffix, key in (
        ("http_communication", "native_source_inventory"),
        ("vbus_communication", "passive_observation"),
        ("configuration_discovery_status", "hardware_discovery"),
    ):
        entity_id = registry.async_get_entity_id(
            "sensor", "deltasol", f"{entry.entry_id}_{suffix}"
        )
        if entity_id is not None:
            diagnostic_keys[entity_id] = key
            state = hass.states.get(entity_id)
            live[key] = state is not None and key in state.attributes
        else:
            live[key] = False
    report = await hass.async_add_executor_job(
        recorder_archive_observations,
        directory / "home-assistant_v2.db",
        entity_ids,
        started,
        finished,
        diagnostic_keys,
        diagnostic_started,
    )
    report["live_diagnostic_keys"] = live
    return report


async def native_telemetry_publication_measurement(
    hass, entry, registry, directory, entity_id
):
    """Measure state/Recorder churn for identical values with advancing packets."""
    await await_parameter_start(entry)
    relay = getattr(entry.runtime_data, "vbus_coordinator", None)
    if relay is not None:
        async with asyncio.timeout(240):
            while inventory_refresh_pending(relay, include_controls=True):
                await asyncio.sleep(0.1)
        await hass.async_block_till_done()
    from homeassistant.components.recorder import get_instance
    from homeassistant.core import EVENT_STATE_CHANGED
    from homeassistant.helpers import entity_registry as er

    coordinator = entry.runtime_data.coordinator
    peer_state = (
        Peer.temperature,
        Peer.all_packet_timestamps,
        Peer.packet_timestamp,
        Peer.snapshot_timestamp,
    )
    entity_ids = {
        row.entity_id
        for row in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    communication_id = registry.async_get_entity_id(
        "sensor", "deltasol", f"{entry.entry_id}_http_communication"
    )
    events = []
    remove_listener = hass.bus.async_listen(
        EVENT_STATE_CHANGED, lambda event: events.append(event.data["entity_id"])
    )
    initial_state = hass.states.get(entity_id)
    assert initial_state is not None
    initial_attributes = dict(initial_state.attributes)
    semantic_entities = {
        candidate
        for candidate in entity_ids
        if (state := hass.states.get(candidate)) is not None
        and (
            "property_identity" in state.attributes
            or state.attributes.get("native_function_slot") is not None
        )
    }
    assert entity_id in semantic_entities
    initial_semantic_states = {
        candidate: (
            hass.states.get(candidate).state,
            dict(hass.states.get(candidate).attributes),
        )
        for candidate in semantic_entities
    }
    started = time.time()
    packet_stamps = []
    packet_observations_valid = True
    semantic_state_stable = True
    changed_semantic_entities = set()
    try:
        Peer.temperature = (42.0, "°C")
        Peer.all_packet_timestamps = True
        Peer.packet_timestamp = int(time.time())
        Peer.snapshot_timestamp = Peer.packet_timestamp
        for _ in range(3):
            Peer.packet_timestamp += 1
            Peer.snapshot_timestamp = Peer.packet_timestamp
            await coordinator.async_refresh()
            await hass.async_block_till_done()
            endpoint = coordinator.data.get(SENSOR_UID)
            packet_observations_valid = packet_observations_valid and bool(
                coordinator.last_update_success
                and endpoint is not None
                and endpoint.value == 42
                and endpoint.packet_at is not None
                and int(endpoint.packet_at.timestamp()) == Peer.packet_timestamp
            )
            if endpoint is not None and endpoint.packet_at is not None:
                packet_stamps.append(endpoint.packet_at)
            current_state = hass.states.get(entity_id)
            semantic_state_stable = semantic_state_stable and bool(
                current_state is not None
                and current_state.state == initial_state.state
                and dict(current_state.attributes) == initial_attributes
            )
            for candidate in semantic_entities:
                state = hass.states.get(candidate)
                if (
                    state is None
                    or (state.state, dict(state.attributes))
                    != initial_semantic_states[candidate]
                ):
                    changed_semantic_entities.add(candidate)
                    semantic_state_stable = False
    finally:
        remove_listener()
        (
            Peer.temperature,
            Peer.all_packet_timestamps,
            Peer.packet_timestamp,
            Peer.snapshot_timestamp,
        ) = peer_state
    finished = time.time()
    await get_instance(hass).async_block_till_done()
    recorder = await hass.async_add_executor_job(
        recorder_archive_observations,
        directory / "home-assistant_v2.db",
        entity_ids,
        started,
        finished,
        {communication_id: "native_source_inventory"} if communication_id else None,
    )
    recorded = recorder.get("entities", {})
    semantic_recorder_rows = {
        candidate: recorded.get(candidate, {}).get("state_rows", 0)
        for candidate in semantic_entities
    }
    semantic_events = [item for item in events if item in semantic_entities]

    def compact(value):
        rendered = repr(value)
        return rendered if len(rendered) <= 240 else rendered[:237] + "..."

    semantic_state_transitions = {}
    for candidate in sorted(changed_semantic_entities):
        state = hass.states.get(candidate)
        before_state, before_attributes = initial_semantic_states[candidate]
        after_attributes = dict(state.attributes) if state is not None else {}
        semantic_state_transitions[candidate] = {
            "before_state": before_state,
            "after_state": state.state if state is not None else None,
            "changed_attributes": {
                name: {
                    "before": compact(before_attributes.get(name)),
                    "after": compact(after_attributes.get(name)),
                }
                for name in before_attributes.keys() | after_attributes.keys()
                if before_attributes.get(name) != after_attributes.get(name)
            },
        }
    publication = {
        "stable_entity": entity_id,
        "semantic_entity_count": len(semantic_entities),
        "measurement_state_events": len(semantic_events),
        "changed_semantic_entities": sorted(changed_semantic_entities),
        "semantic_state_transitions": semantic_state_transitions,
        "integration_state_events": sum(item in entity_ids for item in events),
        "http_diagnostic_state_events": (
            events.count(communication_id) if communication_id else 0
        ),
        "measurement_recorder_rows": sum(semantic_recorder_rows.values()),
        "semantic_recorder_rows_by_entity": {
            candidate: count
            for candidate, count in semantic_recorder_rows.items()
            if count
        },
        "integration_recorder_rows": recorder.get("state_rows"),
        "integration_recorder_linked_attribute_bytes": recorder.get(
            "linked_attribute_bytes"
        ),
        "native_inventory_recorder": recorder.get("diagnostic_keys", {}).get(
            "native_source_inventory"
        ),
        "packet_observations_valid": packet_observations_valid,
        "semantic_state_stable": semantic_state_stable,
        "recorder_status": recorder.get("status"),
        "packet_timestamps": [stamp.isoformat() for stamp in packet_stamps],
        "interval_seconds": round(finished - started, 3),
        "identical_value": hass.states.get(entity_id).state,
        "simulation": "controlled loopback HTTP packet timestamps",
    }
    print(
        "NATIVE_TELEMETRY_PUBLICATION " + json.dumps(publication, sort_keys=True),
        flush=True,
    )
    inventory = publication["native_inventory_recorder"]
    assert (
        packet_observations_valid
        and semantic_state_stable
        and len(packet_stamps) == 3
        and all(left < right for left, right in pairwise(packet_stamps))
        and publication["measurement_state_events"] == 0
        and publication["measurement_recorder_rows"] == 0
        and recorder["status"] == "measured"
        and inventory is not None
        and inventory["rows_with_excluded_key"] == 0
    ), publication


async def paired_performance(
    hass, entry, directory, phase, started, before, normal_read_gap, *, registry
):
    """Same native workload on independent exact predecessor/candidate installs."""
    await await_parameter_start(entry)
    startup = performance_delta(before, started)
    runtime = entry.runtime_data
    if runtime.auto_start_task:
        await runtime.auto_start_task
    if runtime.capture_task:
        await runtime.capture_task
    assert runtime.capture is not None
    assert runtime.capture.status == "complete", runtime.capture.status
    assert runtime.capture.offset == len(qualification_fixture_names())
    assert len(runtime.capture.catalog.definitions) == 15680
    relay = vbus_owner(runtime)
    capture_ready = performance_delta(before, started)
    scan_before = performance_counters()
    scan_started = time.monotonic()
    scan_started_at = time.time()
    trace = []
    initial_grant_active = Peer.owner.locked()
    assert Peer.cadence_trace is None
    Peer.cadence_trace = trace
    # Measure the same real archive workload for both exact artifacts.
    # A lightweight loop callback records delay, not extra HA/VBus work.
    loop = asyncio.get_running_loop()
    sample_interval = 0.1
    loop_delays = []
    missed_slots = 0
    expected = loop.time() + sample_interval
    cpu_started = time.process_time()
    loop_cpu_started = time.thread_time()

    def sample_loop():
        nonlocal expected, missed_slots, handle
        now = loop.time()
        delay = max(0.0, now - expected)
        loop_delays.append(delay)
        missed = int(delay / sample_interval)
        missed_slots += missed
        expected += (missed + 1) * sample_interval
        handle = loop.call_at(expected, sample_loop)

    handle = loop.call_at(expected, sample_loop)
    try:
        await refresh_external_inventory(relay)
        await hass.async_block_till_done()
    finally:
        handle.cancel()
        Peer.cadence_trace = None
    loop_cpu_seconds = time.thread_time() - loop_cpu_started
    process_cpu_seconds = time.process_time() - cpu_started
    finished = time.monotonic()
    scan_finished_at = time.time()
    archive = performance_delta(scan_before, scan_started)
    initialized = performance_delta(before, started)
    # Linux isolated HA process peak includes HA, peer and test workload.
    # Sample before the Recorder query, outside the measured archive interval.
    import resource

    archive_peak_rss_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    archive_wire = archive_wire_summary(trace, scan_started, finished)
    archive_wire["initial_grant_active"] = initial_grant_active
    archive_wire["untraced_grants"] = max(0, archive["grants"] - len(trace))
    assert relay.last_update_success
    assert relay._configuration_catalog().matches(ADDRESS, CHANGESET)
    controls = set(relay.data.capabilities) | set(relay.data.configuration)
    assert len(relay.data.configuration) >= 184
    assert Peer.writes == Peer.saves == Peer.bulk_saves == 0
    metrics = {
        "phase": phase,
        "pacing": "identical accelerated peer; not physical timing",
        "startup": startup,
        "capture_ready": capture_ready,
        "archive": archive,
        "archive_status": "complete",
        "archive_wire": archive_wire,
        "initialized": initialized,
        "controls": sorted(controls),
        "operational": sorted(operational_ids(relay.data)),
        "entry_id": entry.entry_id,
        "archive_process_peak_rss_kib": archive_peak_rss_kib,
        "archive_resource_usage": {
            "process_cpu_seconds": process_cpu_seconds,
            "event_loop_thread_cpu_seconds": loop_cpu_seconds,
            "event_loop_sample_interval_seconds": sample_interval,
            "event_loop_sample_count": len(loop_delays),
            "event_loop_missed_slots": missed_slots,
            "event_loop_max_delay_seconds": max(loop_delays, default=None),
            "event_loop_p95_delay_seconds": (
                sorted(loop_delays)[(95 * len(loop_delays) - 1) // 100]
                if loop_delays
                else None
            ),
            "basis": "isolated HA process including peer and test workload",
        },
    }
    metrics["archive_recorder"] = await native_archive_recorder(
        hass,
        entry,
        registry,
        directory,
        scan_started_at,
        scan_finished_at,
        # Include initialization/capture transitions in the exclusion proof.
        # Keep the existing archive byte/row comparison window unchanged.
        diagnostic_started=scan_started_at - (scan_started - started),
    )
    cold_path = directory / "performance-cold.json"
    if phase == "restored":
        cold = json.loads(cold_path.read_text(encoding="utf-8"))
        assert cold["entry_id"] == entry.entry_id
        assert set(cold["controls"]) <= controls
        cohort = directory / "performance-cohort.json"
        if cohort.exists():
            # Only the exact candidate has the paired baseline cohort file.
            # Do not impose new exclusion requirements on the predecessor.
            archives = (cold["archive_recorder"], metrics["archive_recorder"])
            for key in ("passive_observation", "hardware_discovery"):
                assert all(
                    report["status"] == "measured"
                    and report["live_diagnostic_keys"].get(key)
                    and key in report["diagnostic_keys"]
                    for report in archives
                ), (key, archives)
                rows = [report["diagnostic_keys"][key] for report in archives]
                assert sum(row["state_rows"] for row in rows) > 0, (key, rows)
                assert not any(row["rows_with_excluded_key"] for row in rows), (
                    key,
                    rows,
                )
            inventory = archives[1]
            assert (
                inventory["status"] == "measured"
                and inventory["live_diagnostic_keys"].get("native_source_inventory")
                and "native_source_inventory" in inventory["diagnostic_keys"]
            ), inventory
            inventory_rows = inventory["diagnostic_keys"]["native_source_inventory"]
            assert inventory_rows["state_rows"] > 0
            assert inventory_rows["rows_with_excluded_key"] == 0
        ids = (
            set(json.loads(cohort.read_text(encoding="utf-8")))
            if cohort.exists()
            else operational_ids(relay.data)
        )
        assert ids and ids <= operational_ids(relay.data)
        with (
            patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 1.5),
            patch(
                "custom_components.deltasol.DISCOVERY_BATCH_GAP_SECONDS",
                normal_read_gap,
            ),
        ):
            metrics["cadence"] = await scheduled_cadence(relay, ids, 65)
        # The same observation is recorded for the predecessor even when
        # it fails a current acceptance criterion. Gate the candidate only.
        metrics["field_paced"] = await field_paced_cadence(relay, ids, normal_read_gap)
        assert Peer.writes == Peer.saves == Peer.bulk_saves == 0
    if phase == "restored":
        # Compare actual retained/reconnect read costs, without repeating
        # the candidate's full safety and mutation lifecycle on both artifacts.
        metrics["connection_modes"] = await keep_connected_lifecycle(
            hass, entry, registry, comparison_only=True
        )
        assert Peer.writes == Peer.saves == Peer.bulk_saves == 0
    (directory / f"performance-{phase}.json").write_text(
        json.dumps(metrics, sort_keys=True), encoding="utf-8"
    )
    print("DEVELOPER_PAIRED_PERFORMANCE " + json.dumps(metrics), flush=True)


def verify_native_vbus_profile(hass, entry, registry):
    """Require actual applied read-only VBus evidence, independently of HTTP."""
    runtime = entry.runtime_data
    test = runtime.performance_test
    relay = vbus_owner(runtime)
    effective = relay.api.parameter_timing()
    report = next(
        row
        for row in (test.latest, *test.verified_reports, test.previous)
        if row and row["finished_at"] == effective["report"]
    )
    gap = effective["background_gap_seconds"]
    # The healthy independent peer requires no artificial inter-grant gap.
    assert gap == 0, effective
    verified = [
        sample
        for sample in report["samples"]
        if sample["status"] == "passed"
        and sample["verified"] == sample["requested"]
        and sample["elapsed_seconds"] > 0
        and sample["sessions"] == sample["tcp_connections"] == 1
        and not sample["failed_sessions"]
        and not sample["release_failures"]
        and not sample["read_resync_attempts"]
        and sample.get("timing", {}).get("candidate") == gap
        and gap <= sample["timing"]["actual_gap"] <= gap + 0.25
    ]
    assert len(verified) >= 3, report
    assert all(sample.get("occupied_seconds", 0) > 0 for sample in verified)
    diagnostic = registry.async_get_entity_id(
        "sensor", "deltasol", f"{entry.entry_id}_vbus_performance"
    )
    assert diagnostic
    assert (
        hass.states.get(diagnostic).attributes["last_verified_at"]
        == effective["report"]
    )
    return effective, report


async def native_automatic_vbus_profile(hass, entry, registry):
    """Prove applied timing on actual normal HA scheduling and real TCP/HTTP."""
    from datetime import UTC, datetime

    runtime = entry.runtime_data
    await await_parameter_start(entry)
    before = (Peer.writes, Peer.saves, Peer.bulk_saves)
    identity = registry.async_get_entity_id(
        "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
    )
    assert identity
    print("COMMUNICATION_TIMED native Automatic options start", flush=True)
    async with asyncio.timeout(30):
        flow = hass.config_entries.options
        result = await flow.async_init(entry.entry_id)
        assert result["step_id"] == "init"
        from homeassistant.helpers.selector import SelectSelector

        visible = result["data_schema"].schema
        preferences = {
            **entry.options,
            "scan_interval": 0,
            "vbus_maximum_load": (
                "0" if isinstance(visible["vbus_maximum_load"], SelectSelector) else 0
            ),
            "periodic_vbus_performance_test": False,
            "keep_connected": False,
        }
        result = await flow.async_configure(
            result["flow_id"],
            {key: value for key, value in preferences.items() if key in visible},
        )
        assert result["type"] == "create_entry", result
        await hass.async_block_till_done()
        # The background startup task also performs optional commissioning
        # and restores capture. Native readiness is the actual refreshed
        # controller and relay observations, not completion of that task.
        # Do not cancel that task when the readiness deadline expires.
        while True:
            current = getattr(entry, "runtime_data", None)
            owner = vbus_owner(current) if current is not None else None
            if (
                current is not runtime
                and owner is not None
                and not current.closing
                and current.coordinator.last_update_success
                and owner.last_update_success
                and owner.data
                and owner.data.controller
                and owner.data.known_relays
            ):
                break
            await asyncio.sleep(0.1)
    runtime = entry.runtime_data
    telemetry, relay = runtime.coordinator, vbus_owner(runtime)
    test = runtime.performance_test
    assert relay and telemetry.http_timing.minimum_interval == 0
    assert not test.periodic
    assert (
        registry.async_get_entity_id(
            "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
        )
        == identity
    )
    print("COMMUNICATION_TIMED HTTP measurement start", flush=True)
    await await_http_profile(telemetry)
    print("COMMUNICATION_TIMED HTTP profile verified; VBus measurement", flush=True)
    try:
        async with asyncio.timeout(180):
            joint = last_state = None
            while True:
                state = (
                    test.commissioning_status,
                    test.wait_reason,
                    len(test.samples),
                    relay.api.parameter_timing().get("report"),
                )
                if state != last_state:
                    print("COMMUNICATION_VBUS " + repr(state), flush=True)
                    last_state = state
                # Require the actual applied report and native HTTP profile
                # to coexist during ordinary traffic, not just independently.
                timing = telemetry.http_timing
                report_id = relay.api.parameter_timing().get("report")
                if (
                    report_id
                    and timing.latest
                    and not timing.active
                    and not timing.requested
                    and not timing.continuation_pending
                    and timing.recovery_at is None
                    and not telemetry.http_recovery_reason
                    and telemetry.last_update_success
                ):
                    profiles = (report_id, timing.latest["finished_at"])
                    polls = telemetry.http_statistics["successful_polls"]
                    health = relay.api.parameter_transport_health()
                    if joint is None or joint[:2] != profiles:
                        joint = (
                            *profiles,
                            polls,
                            Peer.paced_http["renewed"],
                            health["successful_sessions"],
                            health["failed_sessions"],
                            health["release_failures"],
                        )
                    elif (
                        polls >= joint[2] + 2
                        and Peer.paced_http["renewed"] >= joint[3] + 2
                        and telemetry.http_statistics["comparable_poll_windows"] >= 2
                        and not timing.degraded_windows
                        and health["successful_sessions"] >= joint[4] + 2
                        and health["failed_sessions"] == joint[5]
                        and health["release_failures"] == joint[6]
                    ):
                        break
                else:
                    joint = None
                # No forced refreshes, sample injection or patched timing.
                await asyncio.sleep(0.1)
    except TimeoutError as error:
        raise AssertionError(
            "Automatic communication profiles not jointly verified",
            {
                "http": telemetry.http_timing.last_result,
                "http_current": telemetry.http_timing.latest,
                "http_polls": telemetry.http_statistics,
                "peer_http": dict(Peer.paced_http),
                "timing": relay.api.parameter_timing(),
                "commissioning": test.commissioning_status,
                "owner": {
                    "startup_commissioning": relay._commissioning,
                    "last_full_attempt": relay._last_full_attempt,
                    "priority_work": relay.has_priority_control_work(),
                    "capture": runtime.capture.status if runtime.capture else None,
                    "incomplete": relay.data.incomplete,
                    "failed_objects": relay.data.failed_objects,
                    "inventory_cursor": relay.data.inventory_cursor,
                    "selectors": relay.data.selector_coverage,
                    "operational_remaining": relay.data.operational_deadline(
                        datetime.now(UTC), relay._operational_refresh_interval()
                    ),
                },
                "report": test.report(),
                "transport": relay.api.parameter_transport_health(),
            },
        ) from error
    http_profile = await await_http_profile(telemetry)
    effective, report = verify_native_vbus_profile(hass, entry, registry)
    assert Peer.paced_http["renewed"] >= 2
    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == before
    print(
        "NATIVE_CONTRACT applied automatic VBus profile "
        + json.dumps({"http": http_profile, "timing": effective, "report": report}),
        flush=True,
    )


# One definition for actual persisted developer continuations and full archive
# restoration. The initial small catalogue transition remains separate.
SMALL_ARCHIVE_CONTINUATIONS = (
    "smoke-actions-stored",
    "smoke-recovery-stored",
    "smoke-archive-stored",
)
FULL_ARCHIVE_CONTINUATIONS = (
    "smoke-arrangement-stored",
    "smoke-monitoring-stored",
    "smoke-fallback-stored",
)
DEVELOPER_CONTINUATIONS = (*SMALL_ARCHIVE_CONTINUATIONS, *FULL_ARCHIVE_CONTINUATIONS)


async def developer_smoke(directory, phase):
    """Short real-HA startup/auth/panel check; not artifact qualification."""
    from datetime import UTC, datetime, timedelta

    from aiohttp import ClientSession
    from homeassistant import bootstrap, loader
    from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
    from homeassistant.components.frontend import DATA_PANELS
    from homeassistant.components.recorder import get_instance
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers import entity_registry as er

    phase_started = time.time()
    performance = phase in ("smoke-performance-cold", "smoke-performance-restored")
    initial_smoke = phase in ("smoke", "smoke-browser")
    communication = phase == "smoke-communication"
    communication_prepare = phase == "smoke-communication-prepare"
    restoration_prepare = phase == "smoke-restoration-prepare"
    early_restore = phase == "smoke-restoration-stored"
    archive_prepare = restoration_prepare or phase == "smoke-performance-cold"
    cold = initial_smoke or archive_prepare or communication_prepare
    if archive_prepare or communication_prepare:
        archive = directory / "deltasol" / "BXPLUS_2.08.zip"
        archive.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile("/reference/BXPLUS_2.08.zip", archive)
    hass = HomeAssistant(str(directory))
    loader.async_setup(hass)
    hass.config.skip_pip = True
    if phase == "smoke-browser":
        # The real browser must enter a commissioned isolated HA, just as
        # during the packaged upgrade. Do not seed any integration state.
        from homeassistant.components.onboarding.const import STEPS
        from homeassistant.helpers.storage import Store

        await Store(hass, 4, "onboarding", private=True).async_save(
            {"done": list(STEPS)}
        )
    config = {
        "homeassistant": {
            "name": "Isolated DeltaSol developer smoke",
            "latitude": 0,
            "longitude": 0,
            "elevation": 0,
            "unit_system": "metric",
            "time_zone": "UTC",
        },
        "deltasol": {},
        "frontend": {},
        "recorder": {
            "exclude": {"entities": ["sensor.qualification_history_excluded"]}
        },
        "history": {},
    }
    # Legacy HA still reads YAML on every boot. Current HA confirms the
    # initial trial and must reuse stable storage with no YAML on restart.
    if phase not in (
        "smoke-restart-stored",
        *DEVELOPER_CONTINUATIONS,
        "smoke-performance-restored",
        "smoke-restoration-stored",
        "smoke-communication",
    ):
        config["http"] = {"server_host": "127.0.0.1", "server_port": 18123}
    sys.path.insert(0, str(directory))
    initial_catalog = (
        patch(
            "custom_components.deltasol.load_catalog",
            return_value=small_capture_catalog(),
        )
        if phase in SMALL_ARCHIVE_CONTINUATIONS
        else nullcontext()
    )
    from custom_components import deltasol

    if phase == "smoke-monitoring-stored":
        from custom_components.deltasol.catalog import CatalogError

        initial_catalog = patch(
            "custom_components.deltasol.load_catalog",
            side_effect=CatalogError("Qualification catalogue unavailable"),
        )

    normal_read_gap = deltasol.DISCOVERY_BATCH_GAP_SECONDS
    pacing = ExitStack()
    boundary = None
    stopped = False
    restoration_trace = []
    if early_restore:
        # External controller changes while HA is stopped. The persisted
        # registry and observations remain untouched; only real protocol
        # reads can publish the new ordinary preference value.
        assert Peer.settings[18260] == 0
        Peer.settings[18260] = 1
        assert Peer.cadence_trace is None
        Peer.cadence_trace = restoration_trace

    def developer_capture_boundary(next_phase):
        runtime = entry.runtime_data
        relay = vbus_owner(runtime)
        capture = runtime.capture
        assert relay.last_update_success and capture and capture.status == "complete"
        assert not runtime.capture_task or runtime.capture_task.done()
        # A partial startup snapshot is not the stored action-test contract.
        required = {
            SELECT_UID,
            "isolated-gateway_7112_TemperatureHysteresisSelector_configuration",
        }
        cohort = relay.data.capabilities.keys() | relay.data.configuration.keys()
        assert required <= cohort, sorted(required - cohort)
        return {
            "next_phase": next_phase,
            "entry_id": entry.entry_id,
            "capture_started_at": capture.started_at,
            "capture_offset": capture.offset,
            "cohort": sorted(
                relay.data.capabilities.keys() | relay.data.configuration.keys()
            ),
        }

    async def developer_actions():
        fixture = small_capture_catalog()
        runtime = entry.runtime_data
        relay = vbus_owner(runtime)
        select = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
        assert select
        previous = hass.states.get(select).state
        try:
            await rejected_authentication_action(hass, entry, select, sensor)
        finally:
            Peer.deny = False
        await relay.async_refresh()
        assert relay.last_update_success
        assert hass.states.get(select).state == previous
        assert Peer.writes == Peer.saves == 0
        display = registry.async_get_entity_id(
            "select",
            "deltasol",
            "isolated-gateway_7112_TemperatureHysteresisSelector_configuration",
        )
        assert display and hass.states.get(display).state == "°C"
        sessions_before = Peer.sessions
        async with asyncio.timeout(30):
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": display, "option": "°F"},
                blocking=True,
            )
        assert hass.states.get(display).state == "°F"
        assert Peer.settings[60] == 1 and Peer.saves == 1
        assert Peer.writes == 0
        # Small fixture has no installed thermal functions. A unit
        # change must not schedule every possible profile object.
        sessions = Peer.sessions - sessions_before
        assert sessions <= 12, sessions
        print(
            f"DEVELOPER_VBUS unit change PASS sessions={sessions}",
            flush=True,
        )
        # Exercise the same fault-to-foreground journey as the
        # packaged upgrade, using production pacing and one owner.
        await native_transport_fault_recovery(relay)
        button = registry.async_get_entity_id(
            "button", "deltasol", f"{entry.entry_id}_configuration_discovery"
        )
        select = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
        assert button and select
        Peer.events.clear()
        Peer.offer_waiting.clear()
        Peer.offer_release.clear()
        sessions_before = Peer.sessions

        async def select_option(entity_id, option):
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": entity_id, "option": option},
                blocking=True,
            )

        with (
            patch("custom_components.deltasol.load_catalog", return_value=fixture),
            patch("custom_components.deltasol.discovery.BATCH_SIZE", 1),
        ):
            async with asyncio.timeout(45):
                status = registry.async_get_entity_id(
                    "sensor",
                    "deltasol",
                    f"{entry.entry_id}_configuration_discovery_status",
                )
                progress = registry.async_get_entity_id(
                    "sensor",
                    "deltasol",
                    f"{entry.entry_id}_configuration_discovery_progress",
                )
                assert status and progress
                mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
                Peer.hold_next_grant = True
                try:
                    await hass.services.async_call(
                        "button", "press", {"entity_id": button}, blocking=True
                    )
                    async with asyncio.timeout(10):
                        while not Peer.offer_waiting.is_set():
                            await asyncio.sleep(0.01)
                    assert Peer.owner.locked()
                    assert hass.states.get(status).state == "running"
                    assert hass.states.get(select).state not in (
                        "unknown",
                        "unavailable",
                    )
                    assert hass.states.get(display).state == "°F"
                    relay_action = asyncio.create_task(select_option(select, "Off"))
                    unit_action = asyncio.create_task(select_option(display, "°C"))
                    await asyncio.sleep(0.1)
                    assert not relay_action.done() and not unit_action.done()
                    assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations
                    assert "missing" not in Peer.events
                finally:
                    Peer.hold_next_grant = False
                    Peer.offer_release.set()
                await asyncio.gather(relay_action, unit_action)
                while hass.states.get(status).state != "complete":
                    await asyncio.sleep(0.05)
                assert float(hass.states.get(progress).state) == 100
                assert hass.states.get(status).attributes["candidate_count"] == 3
                assert hass.states.get(status).attributes["scanned_count"] == 3
        assert Peer.events.index("relay_write") < Peer.events.index("missing")
        assert Peer.events.index("save") < Peer.events.index("missing")
        assert Peer.mode == 0 and Peer.settings[60] == 0
        assert Peer.writes == 1 and Peer.saves == 2
        assert hass.states.get(select).state == "Off"
        assert hass.states.get(display).state == "°C"
        assert float(hass.states.get(sensor).state) == 42
        sessions = Peer.sessions - sessions_before
        assert sessions <= 20, sessions
        print(
            f"DEVELOPER_VBUS foreground contention PASS sessions={sessions}",
            flush=True,
        )

    async def developer_recovery():
        fixture = small_capture_catalog()
        runtime = entry.runtime_data
        relay = vbus_owner(runtime)
        button = registry.async_get_entity_id(
            "button", "deltasol", f"{entry.entry_id}_configuration_discovery"
        )
        select = registry.async_get_entity_id("select", "deltasol", SELECT_UID)
        display = registry.async_get_entity_id(
            "select",
            "deltasol",
            "isolated-gateway_7112_TemperatureHysteresisSelector_configuration",
        )
        assert button and select and display
        # Exercise the recovery listener's full lifecycle: start
        # offline, recover in place, pause a real capture, then unload.
        expected = set(relay.data.capabilities) | set(relay.data.configuration)
        with (
            patch("custom_components.deltasol.load_catalog", return_value=fixture),
            patch("custom_components.deltasol.discovery.BATCH_SIZE", 1),
        ):
            async with asyncio.timeout(60):
                Peer.deny_http = Peer.deny = True
                try:
                    assert await hass.config_entries.async_reload(entry.entry_id)
                    await await_parameter_start(entry)
                    runtime = entry.runtime_data
                    assert not vbus_owner(runtime).last_update_success
                finally:
                    Peer.deny_http = Peer.deny = False
                await runtime.coordinator.async_refresh()
                await vbus_owner(runtime).async_refresh()
                await await_parameter_start(entry)
                # Startup readiness is not the complete pre-fault
                # control cohort. Optional capture is intentionally
                # deferred while recovery still owns the grant plan.
                await await_native_control_recovery(
                    vbus_owner(runtime), expected, timeout=30
                )
                assert entry.runtime_data is runtime
                assert hass.states.get(select).state == "Off"
                assert hass.states.get(display).state == "°C"
                capture = await start_held_capture(hass, entry, button)
                try:
                    await hass.services.async_call(
                        "button",
                        "press",
                        {"entity_id": button},
                        blocking=True,
                    )
                finally:
                    Peer.offer_release.set()
                await runtime.capture_task
                assert capture.status == "paused" and capture.offset == 1, (
                    capture.status,
                    capture.offset,
                    capture.error,
                )
                assert await hass.config_entries.async_reload(entry.entry_id), (
                    entry.state,
                    entry.reason,
                )
                await await_parameter_start(entry)
                paused = entry.runtime_data.capture
                assert paused.status == "paused"
                assert paused.started_at == capture.started_at
                assert paused.offset == capture.offset
                assert entry.runtime_data.capture_task is None
                assert entry.runtime_data.auto_start_task is None
                assert Peer.writes == 1 and Peer.saves == 2
            async with asyncio.timeout(120):
                # Resume the same paused checkpoint before starting
                # the identical active-reload and failed-action chain.
                await hass.services.async_call(
                    "button", "press", {"entity_id": button}, blocking=True
                )
                if entry.runtime_data.capture_task:
                    await entry.runtime_data.capture_task
                assert paused.status == "complete" and paused.offset == 3
                await native_active_capture_reload(hass, entry, registry, button)
            await native_failed_action_recovery(
                hass, entry, registry, restore=True, exercise_browser=True
            )
        print("DEVELOPER_VBUS offline recovery and paused reload PASS", flush=True)

    try:
        if communication or communication_prepare:
            pacing.enter_context(qualification_capture_filter())
        if (
            performance
            or restoration_prepare
            or early_restore
            or phase in FULL_ARCHIVE_CONTINUATIONS
        ):
            pacing.enter_context(qualification_capture_filter())
            pacing.enter_context(
                patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 0.05)
            )
            pacing.enter_context(
                patch("custom_components.deltasol.DISCOVERY_BATCH_GAP_SECONDS", 0.02)
            )
        started = time.monotonic()
        before = performance_counters()
        with initial_catalog:
            assert await bootstrap.async_from_config_dict(config, hass) is hass
            await hass.async_start()
            await hass.async_block_till_done()
            if phase in (
                *DEVELOPER_CONTINUATIONS,
                "smoke-restoration-stored",
            ):
                (entry,) = hass.config_entries.async_entries("deltasol")
                await await_parameter_start(entry)
        await qualify_http_ready(hass, initial_boot=cold)
        if communication_prepare:
            print("COMMUNICATION_PREPARE native onboarding start", flush=True)
        async with asyncio.timeout(30 if communication_prepare else None):
            if cold:
                assert "resol" not in hass.data.get(DATA_PANELS, {})
                flow = hass.config_entries.flow
                result = await flow.async_init(
                    "deltasol",
                    context={"source": "user"},
                    data={"host": "127.0.0.1", "port": 18080},
                )
                assert result["step_id"] == "auth"
                result = await flow.async_configure(
                    result["flow_id"], {"username": "admin", "password": "http-test"}
                )
                assert result["step_id"] == "options"
                result = await flow.async_configure(
                    result["flow_id"], {"scan_interval": 60}
                )
                assert result["type"] == "create_entry"
            await hass.async_block_till_done()
        if phase == "smoke-restart-stored":
            generic_entries = await persisted_generic_lifecycle(
                hass, directory, phase, phase_started
            )
            for generic_entry in generic_entries:
                assert await hass.config_entries.async_remove(generic_entry.entry_id)
        (entry,) = hass.config_entries.async_entries("deltasol")
        assert entry.state == ConfigEntryState.LOADED
        registry = er.async_get(hass)
        sensor = registry.async_get_entity_id(
            "sensor", "deltasol", f"isolated-gateway_{SENSOR_UID}"
        )
        assert sensor and float(hass.states.get(sensor).state) == 42

        if communication_prepare:
            # Use actual native onboarding and a genuine catalogue capture.
            # Only successful setup pacing is accelerated, never the timed
            # Automatic measurement in the separate restored process.
            print("COMMUNICATION_PREPARE fixed options start", flush=True)
            pacing.enter_context(
                patch("custom_components.deltasol.parameters.SESSION_GAP_SECONDS", 0.05)
            )
            pacing.enter_context(
                patch("custom_components.deltasol.DISCOVERY_BATCH_GAP_SECONDS", 0.02)
            )
            async with asyncio.timeout(45):
                options = hass.config_entries.options
                result = await options.async_init(entry.entry_id)
                assert result["step_id"] == "init"
                result = await options.async_configure(
                    result["flow_id"],
                    {
                        "vbus_password": "local-test",
                        "keep_connected": False,
                        "scan_interval": 60,
                        "periodic_vbus_performance_test": False,
                    },
                )
                assert result["type"] == "create_entry", result
                await hass.async_block_till_done()
                await await_parameter_start(entry)
                print("COMMUNICATION_PREPARE parameter owner ready", flush=True)
                runtime = entry.runtime_data
            telemetry = runtime.coordinator
            button = registry.async_get_entity_id(
                "button", "deltasol", f"{entry.entry_id}_vbus_performance_test"
            )
            assert button and telemetry.last_update_success
            assert telemetry.http_timing_evidence(telemetry.data or {})[0] is None
            previous = telemetry.http_timing.last_result
            mutations = (Peer.writes, Peer.saves, Peer.bulk_saves)
            print("COMMUNICATION_PREPARE untimed manual action start", flush=True)
            async with asyncio.timeout(30):
                await hass.services.async_call(
                    "button", "press", {"entity_id": button}, blocking=True
                )
                await telemetry.async_refresh()
            timing = telemetry.http_timing
            assert timing.last_result is not previous
            assert timing.status == "insufficient_timestamp_evidence", (
                timing.last_result
            )
            assert not timing.active and not timing.requested
            assert telemetry.update_interval.total_seconds() == 60
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == mutations == (0, 0, 0)
            print("NATIVE_CONTRACT healthy untimed recalibration PASS", flush=True)
            # Capture is a separate prerequisite of the restored Automatic
            # scenario, not a prerequisite for proving the native HTTP action.
            print("COMMUNICATION_PREPARE capture start", flush=True)
            capture_watchdog_started = time.monotonic()
            try:
                async with asyncio.timeout(60):
                    relay = vbus_owner(runtime)
                    assert relay is not None
                    drain_started = time.monotonic()
                    sessions_before_drain = (
                        relay.api.parameter_transport_health() or {}
                    ).get("sessions", 0)
                    while Peer.owner.locked():
                        await asyncio.sleep(0.01)
                    session_cursor = (relay.api.parameter_transport_health() or {}).get(
                        "sessions", 0
                    )
                    print(
                        "COMMUNICATION_PREPARE prior grant drain "
                        f"elapsed={time.monotonic() - drain_started:.2f}s "
                        f"settled_receipts={session_cursor - sessions_before_drain}",
                        flush=True,
                    )
                    trace = []
                    assert Peer.cadence_trace is None
                    Peer.cadence_trace = trace
                    auto_start_started = time.monotonic()
                    if runtime.auto_start_task:
                        await runtime.auto_start_task
                    print(
                        "COMMUNICATION_PREPARE auto-start ready "
                        f"elapsed={time.monotonic() - auto_start_started:.2f}s "
                        f"capture_offset={runtime.capture.offset if runtime.capture else 0}",
                        flush=True,
                    )
                    if runtime.capture_task:
                        await observe_capture_completion(
                            hass,
                            entry,
                            registry,
                            phase="communication_prepare",
                            trace=trace,
                            session_cursor=session_cursor,
                        )
                        await runtime.capture_task
                    assert runtime.capture and runtime.capture.status == "complete"
                    assert runtime.capture.offset == len(qualification_fixture_names())
            except TimeoutError:
                capture = runtime.capture
                coordinator = runtime.vbus_coordinator
                snapshot = coordinator.data if coordinator else None
                inventory_pending = (
                    snapshot.inventory_pending if snapshot is not None else None
                )
                pending_names = (
                    sorted(inventory_pending[0]) if inventory_pending else []
                )
                capture_positions = (
                    {
                        definition.name: index
                        for index, definition in enumerate(capture.candidates)
                    }
                    if capture is not None
                    else {}
                )
                capture_pending_configuration = []
                if capture is not None and snapshot is not None:
                    capture_started_at = datetime.fromisoformat(capture.started_at)
                    for definition in capture.candidates[capture.offset :]:
                        packed = definition.name in capture.packed_days
                        matches = []
                        for uid, capability in snapshot.configuration.items():
                            if (
                                capability.setting.name != definition.name
                                or capability.setting.index != definition.index
                            ):
                                continue
                            _, observed_at = snapshot.last_observation(uid)
                            raw = capability.raw
                            packed_words_complete = (
                                isinstance(raw, tuple)
                                and len(raw) == 3
                                and all(type(word) is int for word in raw)
                            )
                            matches.append(
                                {
                                    "controller_match": (
                                        capability.controller == capture.controller
                                        and snapshot.controller == capture.controller
                                    ),
                                    "changeset_match": (
                                        capability.changeset == capture.changeset
                                        and snapshot.changeset == capture.changeset
                                    ),
                                    "index_match": (
                                        capability.setting.index == definition.index
                                    ),
                                    "observed_at": (
                                        observed_at.isoformat()
                                        if observed_at is not None
                                        else None
                                    ),
                                    "observed_after_capture_start": (
                                        observed_at is not None
                                        and observed_at >= capture_started_at
                                    ),
                                    "packed": packed,
                                    "packed_words_complete": (
                                        not packed or packed_words_complete
                                    ),
                                }
                            )
                        capture_pending_configuration.append(
                            {
                                "name": definition.name,
                                "index": definition.index,
                                "packed": packed,
                                "live_matches": matches,
                            }
                        )
                hardware_pending_details = None
                if snapshot is not None and snapshot.profile is not None:
                    from custom_components.deltasol.parameters import (
                        hardware_roles_due,
                    )

                    output_registry = (
                        snapshot.profile.native_output_registry()
                        if snapshot.profile.native_output_registry
                        else {}
                    )
                    input_names = {
                        name
                        for name, row in snapshot.input_layout.items()
                        if row[4] is not None
                    }
                    output_due = hardware_roles_due(
                        output_registry,
                        snapshot.output_roles,
                        snapshot.cached_hardware,
                        "output",
                        snapshot.hardware_refresh_after,
                    )
                    input_due = (
                        hardware_roles_due(
                            input_names,
                            snapshot.input_roles,
                            snapshot.cached_hardware,
                            "input",
                            snapshot.hardware_refresh_after,
                        )
                        if snapshot.input_catalog_status == "catalog_verified"
                        else set()
                    )

                    def capture_role_overlap(members, expected, bounds):
                        rows = []
                        for member in sorted(members):
                            name, index = expected[member]
                            row = capture.results.get(name) if capture else None
                            if row is None:
                                continue
                            lower, upper = bounds(name)
                            exact = (
                                row.status == "read"
                                and row.index == index
                                and type(row.value) is int
                                and lower <= row.value <= upper
                            )
                            rows.append(
                                {
                                    "member": member,
                                    "name": name,
                                    "expected_index": index,
                                    "observed_index": row.index,
                                    "status": row.status,
                                    "exact_positive": exact,
                                }
                            )
                        return rows

                    output_expected = {
                        slot: (row[0], row[1]) for slot, row in output_registry.items()
                    }
                    input_expected = {
                        name: (name, snapshot.input_layout[name][1])
                        for name in input_due
                    }
                    output_overlap = capture_role_overlap(
                        output_due, output_expected, lambda _name: (0, 0xFFFF)
                    )
                    input_overlap = capture_role_overlap(
                        input_due,
                        input_expected,
                        lambda name: (
                            (0, 1)
                            if name.endswith("_Moeglich")
                            else (-(2**31), 2**31 - 1)
                        ),
                    )
                    hardware_pending_details = {
                        "refresh_after": (
                            snapshot.hardware_refresh_after.isoformat()
                            if snapshot.hardware_refresh_after is not None
                            else None
                        ),
                        "pending_modules": {
                            slot: sorted(name for name, _ in flags)
                            for slot, flags in snapshot.pending_module_registry.items()
                        },
                        "output_roles_expected": len(output_registry),
                        "output_roles_due_count": len(output_due),
                        "output_roles_due_sample": sorted(output_due)[:12],
                        "input_roles_applicable": len(input_names),
                        "input_roles_due_count": len(input_due),
                        "input_roles_due_sample": sorted(input_due)[:12],
                        "capture_overlap": {
                            "output": {
                                "count": len(output_overlap),
                                "exact_positive": sum(
                                    row["exact_positive"] for row in output_overlap
                                ),
                                "sample": output_overlap[:12],
                            },
                            "input": {
                                "count": len(input_overlap),
                                "exact_positive": sum(
                                    row["exact_positive"] for row in input_overlap
                                ),
                                "sample": input_overlap[:12],
                            },
                        },
                    }
                inventory_state = (
                    {
                        "owner_valid": bool(
                            snapshot.profile
                            and snapshot.controller
                            and snapshot.changeset
                            == snapshot.profile.configuration_changeset
                        ),
                        "hardware_pending": snapshot.hardware_pending,
                        "cursor": snapshot.inventory_cursor,
                        "pending_members": (
                            len(inventory_pending[0]) if inventory_pending else 0
                        ),
                        "pending_names": pending_names,
                        "capture_pending_configuration": (
                            capture_pending_configuration
                        ),
                        "attempted_members": len(snapshot.inventory_attempted),
                        "module_pairs_due": sum(
                            len(flags)
                            for flags in snapshot.pending_module_registry.values()
                        ),
                        "output_roles": len(snapshot.output_roles),
                        "input_roles": len(snapshot.input_roles),
                        "input_catalog_status": snapshot.input_catalog_status,
                        "cached_hardware": len(snapshot.cached_hardware),
                        "hardware_pending_details": hardware_pending_details,
                        "capture_overlap": [
                            {
                                "name": name,
                                "position": capture_positions[name],
                                "status": capture.results[name].status,
                                "index": capture.results[name].index,
                            }
                            for name in pending_names
                            if capture is not None and name in capture.results
                        ],
                    }
                    if snapshot is not None
                    else None
                )
                print(
                    "COMMUNICATION_PREPARE watchdog expired "
                    f"elapsed={time.monotonic() - capture_watchdog_started:.2f}s "
                    f"capture_status={capture.status if capture else None} "
                    f"capture_offset={capture.offset if capture else 0} "
                    f"capture_remaining={len(capture.candidates) - capture.offset if capture else None} "
                    f"capture_wait={capture.grant_wait_reason if capture else None} "
                    f"auto_start_done={bool(runtime.auto_start_task and runtime.auto_start_task.done())} "
                    f"capture_task_done={bool(runtime.capture_task and runtime.capture_task.done())} "
                    f"inventory={json.dumps(inventory_state, sort_keys=True)}",
                    flush=True,
                )
                raise
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == (0, 0, 0)
            print(
                "COMMUNICATION_PREPARE capture complete "
                f"elapsed={time.monotonic() - capture_watchdog_started:.2f}s",
                flush=True,
            )
            boundary = {
                "next_phase": "smoke-communication",
                "entry_id": entry.entry_id,
                "sensor": sensor,
                "capture_started_at": runtime.capture.started_at,
                "capture_offset": runtime.capture.offset,
                "vbus_report": (
                    runtime.performance_test.latest["finished_at"]
                    if runtime.performance_test.latest
                    else None
                ),
            }
            return

        if restoration_prepare:
            # Match the existing full archive preparation rather than the
            # healthy Auto-only commissioning fixture. No calibration action.
            options = hass.config_entries.options
            result = await options.async_init(entry.entry_id)
            assert result["step_id"] == "init", result
            result = await options.async_configure(
                result["flow_id"],
                {"vbus_password": "local-test", "keep_connected": False},
            )
            assert result["type"] == "create_entry", result
            await hass.async_block_till_done()
            await await_parameter_start(entry)
            runtime = entry.runtime_data
            if runtime.auto_start_task:
                await runtime.auto_start_task
            await observe_capture_completion(
                hass, entry, registry, phase="automatic_restart_fixture"
            )
            if runtime.capture_task:
                await runtime.capture_task
            assert runtime.capture and runtime.capture.status == "complete"
            assert runtime.capture.offset == len(qualification_fixture_names())
            assert len(runtime.capture.catalog.definitions) == 15680
            relay = vbus_owner(runtime)
            try:
                await refresh_external_inventory(relay)
            except TimeoutError as error:
                raise AssertionError(
                    "Restart fixture inventory preparation timed out",
                    {
                        "live_controls": len(relay.data.configuration),
                        "inventory_cursor": relay.data.inventory_cursor,
                        "selectors": relay.data.selector_coverage,
                        "timing": relay.api.parameter_timing(),
                        "transport": relay.api.parameter_transport_health(),
                    },
                ) from error
            await hass.async_block_till_done()
            assert len(relay.data.configuration) >= 184, len(relay.data.configuration)
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == (0, 0, 0)
            boundary = developer_capture_boundary("smoke-restoration-stored")
            boundary["sensor"] = sensor
            priority_identity = {}
            for name, kind, expected in (
                ("Heizung_Heizkreis1_Betriebsart", "select", "Auto"),
                ("Display_Invertiert", "switch", "off"),
            ):
                uid = f"isolated-gateway_7112_{name}_configuration"
                entity_id = registry.async_get_entity_id(kind, "deltasol", uid)
                assert entity_id and hass.states.get(entity_id).state == expected
                priority_identity[uid] = [
                    entity_id,
                    registry.async_get(entity_id).device_id,
                ]
            boundary["priority_identity"] = priority_identity
            print(
                "NATIVE_CONTRACT restart fixture inventory ready "
                f"controls={len(boundary['cohort'])}",
                flush=True,
            )
            return

        if early_restore:
            prior = json.loads(
                (directory / "qualification-upgrade-boundary.json").read_text(
                    encoding="utf-8"
                )
            )
            assert prior["next_phase"] == phase
            assert prior["entry_id"] == entry.entry_id and prior["sensor"] == sensor
            runtime = entry.runtime_data
            relay = vbus_owner(runtime)
            started = time.monotonic()
            faulthandler.dump_traceback_later(45, repeat=True, file=sys.stderr)
            task_trace = asyncio.create_task(
                trace_asyncio_tasks("NATIVE_RESTART_ASYNC_TASKS")
            )
            try:
                print("NATIVE_RESTART_RECOVERY_WAIT_START", flush=True)
                await await_native_control_recovery(relay, prior["cohort"])
                print("NATIVE_RESTART_RECOVERY_WAIT_COMPLETE", flush=True)
                if runtime.auto_start_task:
                    print("NATIVE_RESTART_AUTOSTART_WAIT_START", flush=True)
                    await runtime.auto_start_task
                    print("NATIVE_RESTART_AUTOSTART_WAIT_COMPLETE", flush=True)
                if runtime.capture_task:
                    print("NATIVE_RESTART_CAPTURE_WAIT_START", flush=True)
                    await runtime.capture_task
                    print("NATIVE_RESTART_CAPTURE_WAIT_COMPLETE", flush=True)
                capture = runtime.capture
                assert capture and capture.status == "complete"
                assert capture.started_at == prior["capture_started_at"]
                assert capture.offset == prior["capture_offset"]
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == (0, 0, 0)
                print("NATIVE_RESTART_LISTENERS_WAIT_START", flush=True)
                await hass.async_block_till_done()
                print("NATIVE_RESTART_LISTENERS_WAIT_COMPLETE", flush=True)
            finally:
                task_trace.cancel()
                await asyncio.gather(task_trace, return_exceptions=True)
                faulthandler.cancel_dump_traceback_later()
            # Independent priority oracle: genuine released peer reads, and
            # HA's public state/registry after the real persisted restart.
            # Do not compute expected order from runtime scopes or flags.
            for name, kind, expected in (
                ("Heizung_Heizkreis1_Betriebsart", "select", "Auto"),
                ("Display_Invertiert", "switch", "on"),
            ):
                uid = f"isolated-gateway_7112_{name}_configuration"
                entity_id, device_id = prior["priority_identity"][uid]
                assert registry.async_get_entity_id(kind, "deltasol", uid) == entity_id
                assert registry.async_get(entity_id).device_id == device_id
                assert hass.states.get(entity_id).state == expected

            def first_released_read(index):
                return next(
                    grant["grant"]
                    for grant in restoration_trace
                    if grant["end"] is not None
                    and any(
                        address == index and not refused
                        for address, _, refused in grant["read_responses"]
                    )
                )

            operating_grant = first_released_read(14014)
            ordinary_grant = first_released_read(18260)
            assert operating_grant < ordinary_grant, (
                operating_grant,
                ordinary_grant,
            )
            print(
                "NATIVE_CONTRACT retained operating before ordinary preference PASS "
                f"operating_grant={operating_grant} ordinary_grant={ordinary_grant}",
                flush=True,
            )
            Peer.cadence_trace = None
            print(
                "NATIVE_CONTRACT full native restart restoration PASS "
                f"controls={len(prior['cohort'])} "
                f"elapsed={time.monotonic() - started:.2f}s",
                flush=True,
            )
            return

        if communication:
            # A real stopped HA supplies the fixed-policy checkpoint.
            # VBus has real wire pacing; HTTP deliberately has no timestamps.
            prior = json.loads(
                (directory / "qualification-upgrade-boundary.json").read_text(
                    encoding="utf-8"
                )
            )
            assert prior["next_phase"] == phase
            assert prior["entry_id"] == entry.entry_id and prior["sensor"] == sensor
            print("COMMUNICATION_TIMED fixed startup start", flush=True)
            runtime = entry.runtime_data
            # Prove native readiness, an independently applied paced report
            # and the restored capture, not a particular task interleaving.
            # Keep the 30s native deadline and the existing 60s boundary.
            relay = vbus_owner(runtime)
            test = runtime.performance_test
            try:
                async with asyncio.timeout(60):
                    await await_native_control_recovery(relay, {SELECT_UID}, timeout=30)
                    assert runtime.coordinator.last_update_success
                    assert entry.runtime_data is runtime
                    print("COMMUNICATION_TIMED fixed native owner ready", flush=True)
                    last_state = None
                    while True:
                        task = runtime.parameter_start_task
                        if task is not None and task.done():
                            task.result()
                        timing = relay.api.parameter_timing()
                        applied = timing.get("report")
                        capture = runtime.capture
                        state = (
                            test.commissioning_status,
                            test.wait_reason,
                            len(test.samples),
                            applied,
                            task is None or task.done(),
                            capture.status if capture else None,
                        )
                        if state != last_state:
                            print("COMMUNICATION_FIXED_VBUS " + repr(state), flush=True)
                            last_state = state
                        # The applied report can be retained while another
                        # trial runs. Require an actual completed measurement
                        # begun in THIS process, not a restored report or flag.
                        report = next(
                            (
                                row
                                for row in (
                                    test.latest,
                                    *test.verified_reports,
                                    test.previous,
                                )
                                if row
                                and row["status"] == "complete"
                                and row["finished_at"] == applied
                                and applied != prior["vbus_report"]
                                and datetime.fromisoformat(
                                    row["started_at"]
                                ).timestamp()
                                >= phase_started
                            ),
                            None,
                        )
                        if (
                            report
                            and capture
                            and capture.status == "complete"
                            and not runtime.capture_needs_confirmation
                        ):
                            break
                        await asyncio.sleep(0.1)
            except TimeoutError as error:
                snapshot = relay.data
                raise AssertionError(
                    "Fixed-policy paced VBus profile or capture not verified",
                    {
                        "previous_report": prior["vbus_report"],
                        "phase_started": phase_started,
                        "timing": relay.api.parameter_timing(),
                        "commissioning": test.report(),
                        "startup_task_done": runtime.parameter_start_task is None
                        or runtime.parameter_start_task.done(),
                        "capture": runtime.capture.status if runtime.capture else None,
                        "capture_needs_confirmation": (
                            runtime.capture_needs_confirmation
                        ),
                        "inventory_cursor": (
                            snapshot.inventory_cursor if snapshot else None
                        ),
                        "selectors": snapshot.selector_coverage if snapshot else None,
                        "transport": relay.api.parameter_transport_health(),
                    },
                ) from error
            assert (
                runtime.coordinator.http_timing_evidence(
                    runtime.coordinator.data or {}
                )[0]
                is None
            )
            effective, report = verify_native_vbus_profile(hass, entry, registry)
            print(
                "NATIVE_CONTRACT independently measured untimed VBus profile "
                + json.dumps({"timing": effective, "report": report}),
                flush=True,
            )
            fixed = runtime.coordinator.http_timing
            assert fixed.minimum_interval == 60
            capture = runtime.capture
            assert capture and capture.status == "complete"
            assert capture.started_at == prior["capture_started_at"]
            assert capture.offset == prior["capture_offset"]
            assert (Peer.writes, Peer.saves, Peer.bulk_saves) == (0, 0, 0)
            print("COMMUNICATION_TIMED fixed checkpoint restored", flush=True)
            Peer.all_packet_timestamps = True
            Peer.packet_timestamp = int(time.time())
            Peer.snapshot_timestamp = Peer.packet_timestamp
            await native_automatic_vbus_profile(hass, entry, registry)
            await native_telemetry_publication_measurement(
                hass, entry, registry, directory, sensor
            )
            return

        if performance:
            if cold:
                options = hass.config_entries.options
                result = await options.async_init(entry.entry_id)
                assert result["step_id"] == "init", result
                # Measure the actual native parameter initialization, not
                # the unrelated initial HTTP onboarding form.
                started = time.monotonic()
                before = performance_counters()
                result = await options.async_configure(
                    result["flow_id"],
                    {"vbus_password": "local-test", "keep_connected": False},
                )
                assert result["type"] == "create_entry", result
                await hass.async_block_till_done()
            assert entry.state == ConfigEntryState.LOADED
            await paired_performance(
                hass,
                entry,
                directory,
                "cold" if cold else "restored",
                started,
                before,
                normal_read_gap,
                registry=registry,
            )
            return

        if phase in DEVELOPER_CONTINUATIONS:
            identity = json.loads(
                (directory / "developer-smoke-identity.json").read_text(
                    encoding="utf-8"
                )
            )
            assert identity == {"entry": entry.entry_id, "sensor": sensor}
            prior = json.loads(
                (directory / "qualification-upgrade-boundary.json").read_text(
                    encoding="utf-8"
                )
            )
            assert prior["next_phase"] == phase
            assert prior["entry_id"] == entry.entry_id
            runtime = entry.runtime_data
            required = {
                SELECT_UID,
                "isolated-gateway_7112_TemperatureHysteresisSelector_configuration",
            }
            assert required <= set(prior["cohort"]), prior["cohort"]
            if phase == "smoke-monitoring-stored":
                assert prior["active_capture"]
                assert runtime.capture is None
                assert runtime.checkpoint_error == "checkpoint_catalogue_unavailable"
                path = directory / ".storage" / f"deltasol.{entry.entry_id}.discovery"
                stored = json.loads(path.read_text(encoding="utf-8"))["data"]
                assert stored["resume"] is True
                assert stored["capture"]["started_at"] == prior["capture_started_at"]
                assert stored["capture"]["offset"] == prior["capture_offset"]
                # Restore the actual local archive after missing-catalogue
                # startup, without recapture, checkpoint fabrication or writes.
                assert await hass.config_entries.async_reload(entry.entry_id)
                await await_parameter_start(entry)
                runtime = entry.runtime_data
                assert runtime.capture.started_at == prior["capture_started_at"]
                assert runtime.capture.offset >= prior["capture_offset"]
            restoration_started = time.monotonic()
            await await_native_control_recovery(vbus_owner(runtime), prior["cohort"])
            if runtime.auto_start_task:
                await runtime.auto_start_task
            if runtime.capture_task:
                await runtime.capture_task
            capture = runtime.capture
            assert capture and capture.status == "complete"
            assert capture.started_at == prior["capture_started_at"]
            if phase == "smoke-monitoring-stored":
                expected_names = qualification_fixture_names()
                assert capture.offset == len(expected_names)
                assert capture.offset >= prior["capture_offset"]
                assert capture.catalog.matches(ADDRESS, CHANGESET)
                assert {d.name for d in capture.candidates} == expected_names
                # Developer process boundaries retain cumulative peer counters.
                # Compare the real pre-shutdown totals, not a reset-to-zero fixture.
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == tuple(
                    prior["peer"][key] for key in ("writes", "saves", "bulk_saves")
                )
                print(
                    "DEVELOPER_VBUS active capture restart and catalogue recovery PASS",
                    flush=True,
                )
            else:
                assert capture.offset == prior["capture_offset"]
            if phase in (
                "smoke-arrangement-stored",
                "smoke-fallback-stored",
            ):
                assert capture.catalog.matches(ADDRESS, CHANGESET)
                assert {
                    d.name for d in capture.candidates
                } == qualification_fixture_names()
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == tuple(
                    prior["peer"][key] for key in ("writes", "saves", "bulk_saves")
                )
                print(f"NATIVE_CONTRACT exact archive restart {phase} PASS", flush=True)
            # Drain native entity registration after the positively verified
            # cohort returns; do not force a poll or relax the action checks.
            await hass.async_block_till_done()
            for uid in required:
                entity = registry.async_get_entity_id("select", "deltasol", uid)
                assert entity and hass.states.get(entity), {
                    "missing_native_select": uid,
                    "cohort": sorted(
                        vbus_owner(runtime).data.capabilities.keys()
                        | vbus_owner(runtime).data.configuration.keys()
                    ),
                }
            if phase == "smoke-monitoring-stored":
                identities = prior["arrangement_identity"]

                def mismatches():
                    result = {}
                    for uid, (entity_id, device_id, expected) in identities.items():
                        kind = entity_id.split(".", 1)[0]
                        row = registry.async_get(entity_id)
                        actual = hass.states.get(entity_id)
                        if (
                            registry.async_get_entity_id(kind, "deltasol", uid)
                            != entity_id
                            or row is None
                            or row.device_id != device_id
                            or actual is None
                            or actual.state != expected
                        ):
                            result[uid] = {
                                "entity": entity_id,
                                "expected": expected,
                                "actual": actual.state if actual else None,
                                "expected_device": device_id,
                                "actual_device": row.device_id if row else None,
                            }
                    return result

                # Restored writable controls and completed capture do not
                # establish fresh read-only function identity/activity. Observe
                # the same autonomous 90s recovery boundary, without forcing a
                # refresh or accepting a different entity/state.
                try:
                    async with asyncio.timeout(
                        max(0, 90 - (time.monotonic() - restoration_started))
                    ):
                        while mismatches():
                            await asyncio.sleep(0.1)
                except TimeoutError as error:
                    relay = vbus_owner(runtime)
                    raise AssertionError(
                        "Native arrangement identity/state did not recover",
                        {
                            "mismatches": mismatches(),
                            "function_inventory": {
                                name: {
                                    "status": fn.get("status"),
                                    "activity_mode": fn.get("activity_mode"),
                                    "identity_conflict": fn.get("identity_conflict"),
                                }
                                for name, fn in relay.data.native_functions(
                                    relay._configuration_catalog()
                                ).items()
                                if fn.get("status") != "unused"
                            },
                            "selector_coverage": relay.data.selector_coverage,
                            "pending_names": sorted(relay._pending_names),
                            "inventory_cursor": relay.data.inventory_cursor,
                            "transport": relay.api.parameter_transport_health(),
                        },
                    ) from error
                assert not mismatches()
                assert (Peer.writes, Peer.saves, Peer.bulk_saves) == tuple(
                    prior["peer"][key] for key in ("writes", "saves", "bulk_saves")
                )
                print("NATIVE_CONTRACT arrangement activity restart PASS", flush=True)
            button = registry.async_get_entity_id(
                "button", "deltasol", f"{entry.entry_id}_configuration_discovery"
            )
            assert button and "resol" in hass.data.get(DATA_PANELS, {})
            if phase == "smoke-actions-stored":
                # These non-default options were submitted in the previous
                # HA process, not reconstructed from the test boundary.
                from custom_components.deltasol.dashboard import (
                    installation_configuration,
                )

                assert entry.options["static_refresh_seconds"] == 75
                assert entry.options["structural_refresh_seconds"] == 1200
                relay = vbus_owner(runtime)
                assert relay.static_refresh_interval.total_seconds() == 75
                assert relay.structural_refresh_interval.total_seconds() == 1200
                preferences = installation_configuration(entry)
                assert preferences["static_refresh"] == 75
                assert preferences["structural_refresh"] == 1200
                print(
                    "NATIVE_CONTRACT timing options survived HA restart PASS",
                    flush=True,
                )
                await developer_actions()
                if entry.runtime_data.capture_task:
                    await entry.runtime_data.capture_task
                boundary = developer_capture_boundary("smoke-recovery-stored")
            elif phase == "smoke-recovery-stored":
                await developer_recovery()
                boundary = developer_capture_boundary("smoke-archive-stored")
            elif phase == "smoke-archive-stored":
                full_sessions = await representative_archive_refresh(
                    hass, entry, registry, directory, button
                )
                await representative_archive_actions(
                    hass, entry, registry, full_sessions, normal_read_gap
                )
                boundary = developer_capture_boundary("smoke-arrangement-stored")
            elif phase == "smoke-arrangement-stored":
                pacing.close()
                # Reuse the packaged semantic journey after the measured
                # discovery/rotation workload; do not change its sample.
                with (
                    patch(
                        "custom_components.deltasol.parameters.SESSION_GAP_SECONDS",
                        0.05,
                    ),
                    patch(
                        "custom_components.deltasol.DISCOVERY_BATCH_GAP_SECONDS", 0.02
                    ),
                ):
                    async with asyncio.timeout(150):
                        identities = await native_arrangement_activity_dependencies(
                            hass, entry, registry
                        )
                prepared = developer_capture_boundary("smoke-monitoring-stored")
                prepared["arrangement_identity"] = identities
                # Exercise the packaged activation-only EM1 branch, not merely
                # the ordinary positively registered module. Observe the actual
                # failed presence lookup and new live relay capability first.
                # Reacquire the actual current owner after the independent
                # persisted archive and arrangement activity journey.
                runtime = entry.runtime_data
                relay = vbus_owner(runtime)
                assert not runtime.closing and not relay.closing
                assert relay.last_update_success, relay.last_exception
                assert Peer.presence_lookup
                lookups = Peer.unresolved_presence_lookups
                previous = relay.data.observation_times[EM_UID]
                Peer.presence_lookup = False
                try:
                    make_relay_observations_due(relay)
                    async with asyncio.timeout(30):
                        while True:
                            await relay.async_refresh()
                            assert entry.runtime_data is runtime
                            assert relay.last_update_success, (
                                relay.last_exception,
                                relay.api.parameter_transport_health(),
                            )
                            cap = relay.data.capabilities.get(EM_UID)
                            if (
                                Peer.unresolved_presence_lookups > lookups
                                and cap
                                and cap.registration_source
                                == "activation_and_observed_module"
                                and relay.data.observation_times[EM_UID] > previous
                            ):
                                break
                            await asyncio.sleep(0.1)
                    flags = relay.data.module_flags["M1"]
                    assert flags["Modul1_Vorhanden"].status == "not_resolved", flags
                    assert flags["Modul1_Aktiviert"].value == 1, flags
                    await native_priority_control_recovery(
                        hass, entry, registry, EM_UID
                    )
                finally:
                    Peer.presence_lookup = True
                # Do not silently use a stale pre-fault state as the restart
                # expectation. Require the exact native readbacks to survive
                # the intervening EM recovery before shutting HA down.
                await await_native_control_recovery(relay, prepared["cohort"])
                await hass.async_block_till_done()
                for uid, (entity_id, device_id, state) in identities.items():
                    actual = hass.states.get(entity_id)
                    assert actual and actual.state == state, (uid, state, actual)
                    assert registry.async_get(entity_id).device_id == device_id
                with qualification_capture_filter():
                    marker = await native_active_capture_shutdown(
                        hass,
                        entry,
                        button,
                        directory,
                        len(qualification_fixture_names()),
                    )
                stopped = True
                boundary = {
                    **prepared,
                    "capture_started_at": marker["started_at"],
                    "capture_offset": marker["offset"],
                    "active_capture": True,
                }
            elif phase == "smoke-monitoring-stored":
                async with asyncio.timeout(100):
                    await native_monitoring_lifecycle(hass, entry, registry)
                async with asyncio.timeout(120):
                    await native_registry_rebuild_lifecycle(hass, entry, registry)
                await await_native_control_recovery(
                    vbus_owner(entry.runtime_data), prior["cohort"]
                )
                boundary = developer_capture_boundary("smoke-fallback-stored")
            else:
                assert phase == "smoke-fallback-stored"
                async with asyncio.timeout(60):
                    await native_hqm_fallback(hass, entry, registry)
                async with asyncio.timeout(60):
                    await native_actual_output_fallback(hass, entry, registry)
                async with asyncio.timeout(60):
                    await native_heating_packet_fallback(hass, entry, registry)
                # Reuse the packaged fallback journey before Ready, including
                # the retained equivalent module observation after source loss.
                async with asyncio.timeout(120):
                    await native_temperature_fallback(hass, entry, registry)
                await native_passive_bootstrap(hass, entry, registry, directory)
                assert await hass.config_entries.async_remove(entry.entry_id)
                assert "resol" not in hass.data.get(DATA_PANELS, {})
            return

        async def options(enabled):
            flow = hass.config_entries.options
            result = await flow.async_init(entry.entry_id)
            assert result["step_id"] == "init"
            result = await flow.async_configure(
                result["flow_id"],
                {"enable_dashboard": enabled, "show_engineering": enabled},
            )
            assert result["type"] == "create_entry"
            await hass.async_block_till_done()
            assert entry.state == ConfigEntryState.LOADED

        identity = directory / "developer-smoke-identity.json"
        current = {"entry": entry.entry_id, "sensor": sensor}
        if initial_smoke:
            assert "resol" not in hass.data.get(DATA_PANELS, {})
            await options(True)
            identity.write_text(json.dumps(current), encoding="utf-8")
        else:
            assert json.loads(identity.read_text(encoding="utf-8")) == current
        assert "resol" in hass.data[DATA_PANELS]

        from custom_components.deltasol.dashboard import module_url

        if initial_smoke:
            coordinator = entry.runtime_data.coordinator
            power = registry.async_get_entity_id(
                "sensor", "deltasol", f"isolated-gateway_{HQM_SENSOR_UID}"
            )
            assert power and float(hass.states.get(power).state) == 1000
            from homeassistant.helpers import device_registry as hardware_devices

            hardware = hardware_devices.async_get(hass)
            controller_device = hardware.async_get(registry.async_get(sensor).device_id)
            assert (
                "deltasol",
                "vbus:isolated-gateway/00/7112",
            ) in controller_device.identifiers
            assert (
                hass.states.get(sensor)
                .attributes["property_identity"]
                .startswith("isolated-gateway/00/7112/packet/")
            )
            assert (
                hass.states.get(sensor).attributes["capability_identity"]
                == "isolated-gateway/00/7112/input/S1/temperature"
            )
            from custom_components.deltasol.diagnostics import (
                async_get_config_entry_diagnostics,
            )

            exported = await async_get_config_entry_diagnostics(hass, entry)
            sensor_rows = [
                row
                for row in exported["telemetry"]["registered_fields"]
                if row["registered_route"] == SENSOR_UID
            ]
            assert len(sensor_rows) == 1
            assert sensor_rows[0]["device_binding"] == "native_logical"
            assert sensor_rows[0]["native_state"] == "value"
            assert sensor_rows[0]["capability"] == "00/7112/input/S1/temperature"
            assert "isolated-gateway" not in json.dumps(sensor_rows)
            Peer.temperature = (122.0, "°F")
            Peer.thermal_power = (2.0, "kW")
            await coordinator.async_refresh()
            assert float(hass.states.get(sensor).state) == 50
            assert hass.states.get(sensor).attributes["unit_of_measurement"] == "°C"
            assert float(hass.states.get(power).state) == 2000
            assert hass.states.get(power).attributes["unit_of_measurement"] == "W"
            Peer.temperature = (3.0, "bar")
            await coordinator.async_refresh()
            assert float(hass.states.get(sensor).state) == 50
            assert hass.states.get(sensor).attributes["freshness"] == "stale_last_known"
            Peer.temperature = (42.0, "°C")
            Peer.thermal_power = (1000.0, "W")
            await coordinator.async_refresh()
            assert float(hass.states.get(sensor).state) == 42
            assert registry.async_get(sensor).config_entry_id == entry.entry_id
            await native_naming_continuity(hass, entry, registry, sensor, power)
            admin = await hass.auth.async_create_user(
                "Generic smoke administrator", group_ids=[GROUP_ID_ADMIN]
            )
            browser_users = ()
            if phase == "smoke-browser":
                resident = await hass.auth.async_create_user(
                    "Generic smoke resident", group_ids=[GROUP_ID_USER]
                )
                browser_users = (admin, resident)
            # The current packaged candidate owns the complete gateway
            # matrix and shared generic browser journey. Current Draft uses
            # representative VBus-capable and filtered HTTP-only gateways;
            # legacy HA retains its distinct compatibility matrix.
            products = (
                ("KM2", "DL3")
                if phase == "smoke-browser"
                else ("KM2", "DL2Plus", "DL2", "DL3")
            )
            for product in products:
                await native_generic_controller(
                    hass, entry, admin, product, browser_users=browser_users
                )
        hass.states.async_set("sensor.qualification_history_excluded", "17")
        await hass.async_block_till_done()
        await get_instance(hass).async_block_till_done()

        origin = qualification_origin(hass)
        url = module_url(directory / "custom_components/deltasol/frontend")
        async with ClientSession() as session:
            async with session.get(origin + url) as response:
                assert response.status == 200
                assert "deltasol-dashboard" in await response.text()
            for group in (GROUP_ID_ADMIN, GROUP_ID_USER):
                user = await hass.auth.async_create_user(
                    "Disposable smoke user", group_ids=[group]
                )
                token = await hass.auth.async_create_refresh_token(
                    user, client_id=origin + "/"
                )
                try:
                    async with session.ws_connect(origin + "/api/websocket") as ws:
                        assert (await ws.receive_json())["type"] == "auth_required"
                        await ws.send_json(
                            {
                                "type": "auth",
                                "access_token": hass.auth.async_create_access_token(
                                    token
                                ),
                            }
                        )
                        assert (await ws.receive_json())["type"] == "auth_ok"
                        await ws.send_json({"id": 1, "type": "deltasol/dashboard/list"})
                        response = await ws.receive_json(timeout=5)
                        assert response["success"]
                        (view,) = response["result"]
                        assert view["id"] == entry.entry_id
                        assert view["engineering"] == user.is_admin
                        assert any(
                            row["entity_id"] == sensor
                            for asset in view["objects"]
                            for row in asset["capabilities"]
                        )
                        await ws.send_json(
                            {
                                "id": 2,
                                "type": "deltasol/dashboard/engineering",
                                "entry_id": entry.entry_id,
                            }
                        )
                        report = await ws.receive_json(timeout=10)
                        assert report["success"] == user.is_admin
                        now = datetime.now(UTC)
                        await ws.send_json(
                            {
                                "id": 4,
                                "type": "history/history_during_period",
                                "entity_ids": [
                                    sensor,
                                    "sensor.qualification_history_excluded",
                                    "sensor.qualification_never_recorded",
                                ],
                                "start_time": (now - timedelta(days=1)).isoformat(),
                                "end_time": now.isoformat(),
                                "include_start_time_state": False,
                                "minimal_response": False,
                                "no_attributes": False,
                                "significant_changes_only": False,
                            }
                        )
                        history = await ws.receive_json(timeout=15)
                        assert history["success"]
                        observed = history["result"][sensor]
                        assert not history["result"].get(
                            "sensor.qualification_history_excluded"
                        )
                        assert not history["result"].get(
                            "sensor.qualification_never_recorded"
                        )
                        assert any(row["s"] == "unavailable" for row in observed)
                        assert any(
                            row["s"] in ("50", "50.0")
                            and row.get("a", {}).get("unit_of_measurement") == "°C"
                            and (
                                initial_smoke
                                or row.get("lu", row.get("lc", phase_started))
                                < phase_started
                            )
                            for row in observed
                        ), "Recorder did not retain the correctly converted value"
                        assert all(
                            row.get("a", {}).get("unit_of_measurement") == "°C"
                            for row in observed
                            if row["s"] in ("42", "42.0", "50", "50.0")
                        )
                finally:
                    hass.auth.async_remove_refresh_token(token)
                if phase == "smoke-browser":
                    # Use exactly the installed-HA browser contract also run
                    # during package qualification, not a second UI model.
                    await qualify_native_browser(
                        hass, user, entry.entry_id, history_sensor=sensor
                    )
                    print(
                        f"DEVELOPER_NATIVE_BROWSER {group} inspection PASS",
                        flush=True,
                    )
        if phase == "smoke-browser":
            await persisted_generic_lifecycle(
                hass, directory, phase, phase_started, create=True
            )
        assert Peer.sessions == 0 and Peer.writes == 0 and Peer.saves == 0
        if not initial_smoke:
            await options(False)
            assert "resol" not in hass.data.get(DATA_PANELS, {})
            assert registry.async_get(sensor).config_entry_id == entry.entry_id
            assert float(hass.states.get(sensor).state) == 42
            await options(True)
            assert "resol" in hass.data[DATA_PANELS]
            if phase == "smoke-restart-stored":
                # Reproduce the long qualification's first completed capture
                # reload and the two subsequent real transport recoveries on
                # the current native HA, before the full artifact gate.
                fixture = small_capture_catalog()
                from custom_components.deltasol.catalog import (
                    CatalogMissing,
                    CatalogUnavailable,
                )

                downloaded = False
                attempts = []

                def cached_catalog(*args):
                    if not downloaded:
                        raise CatalogMissing("RPT catalogue not cached")
                    return fixture

                def acquire_catalog(*args):
                    nonlocal downloaded
                    attempts.append(True)
                    if len(attempts) == 1:
                        raise CatalogUnavailable("RPT catalogue download failed")
                    downloaded = True
                    return fixture

                with (
                    patch(
                        "custom_components.deltasol.load_catalog",
                        side_effect=cached_catalog,
                    ),
                    patch(
                        "custom_components.deltasol.download_catalog",
                        side_effect=acquire_catalog,
                    ),
                    patch(
                        "custom_components.deltasol.DISCOVERY_START_RETRY_SECONDS", 1
                    ),
                ):
                    async with asyncio.timeout(60):
                        flow = hass.config_entries.options
                        result = await flow.async_init(entry.entry_id)
                        assert result["step_id"] == "init"
                        result = await flow.async_configure(
                            result["flow_id"],
                            {
                                "vbus_password": "local-test",
                                "keep_connected": False,
                                "enable_dashboard": True,
                                "show_engineering": True,
                                "static_refresh_seconds": 75,
                                "structural_refresh_seconds": 1200,
                            },
                        )
                        assert result["type"] == "create_entry"
                        await hass.async_block_till_done()
                        await await_parameter_start(entry)
                        runtime = entry.runtime_data
                        if runtime.auto_start_task:
                            await runtime.auto_start_task
                        assert len(attempts) == 1
                        assert runtime.capture is None
                        assert (
                            runtime.checkpoint_error
                            == "discovery_catalogue_unavailable"
                        )
                        # Recovery comes from ordinary HA polling, not a
                        # button, reload or explicitly triggered refresh.
                        while runtime.capture is None:
                            await asyncio.sleep(0.1)
                        assert len(attempts) == 2
                        # The capture is assigned before _start_capture awaits
                        # checkpoint storage and publishes its background task.
                        assert runtime.auto_start_task is not None
                        await runtime.auto_start_task
                        assert runtime.capture_task is not None
                        await runtime.capture_task
                        assert runtime.capture.status == "complete", (
                            runtime.capture.status,
                            runtime.capture.offset,
                            runtime.capture.error,
                        )
                        assert runtime.capture.offset == 3
                        assert runtime.checkpoint_error is None
                        assert Peer.writes == Peer.saves == 0
                    print(
                        "DEVELOPER_VBUS initial catalogue auto-recovery PASS",
                        flush=True,
                    )
                    started_at = runtime.capture.started_at
                    print("DEVELOPER_VBUS capture PASS; reload start", flush=True)
                    async with asyncio.timeout(60):
                        assert await hass.config_entries.async_reload(entry.entry_id)
                        await await_parameter_start(entry)
                        await hass.async_block_till_done()
                        runtime = entry.runtime_data
                        assert runtime.capture.status == "complete"
                        assert runtime.capture.started_at == started_at
                        assert runtime.capture_task is None
                    print("DEVELOPER_VBUS reload PASS; response recovery", flush=True)
                    discovery_button = registry.async_get_entity_id(
                        "button",
                        "deltasol",
                        f"{entry.entry_id}_configuration_discovery",
                    )
                    assert discovery_button
                    await sustained_discovery_recovery(hass, entry, discovery_button)
                relay = vbus_owner(runtime)
                async with asyncio.timeout(60):
                    before = runtime.coordinator.api.parameter_transport_health()
                    await await_relay_response_fault(
                        relay,
                        "silence_relay_response",
                        expected_resync=before["read_resync_successes"] + 1,
                    )
                    assert not Peer.silence_relay_response
                    assert relay.last_update_success
                    after = runtime.coordinator.api.parameter_transport_health()
                    assert after["read_resync_successes"] == (
                        before["read_resync_successes"] + 1
                    )
                    print("DEVELOPER_VBUS resync PASS; reconnect", flush=True)
                    # The next persisted action phase needs the static unit
                    # selector as well as the operating controls. Require
                    # autonomous recovery of both within the existing bound.
                    expected = operational_ids(relay.data) | {
                        "isolated-gateway_7112_TemperatureHysteresisSelector_configuration",
                    }
                    await await_relay_response_fault(relay, "drop_relay_response")
                    await await_native_control_recovery(relay, expected)
                    assert not Peer.drop_relay_response
                    assert relay.last_update_success
                    assert Peer.writes == Peer.saves == 0
                    assert float(hass.states.get(sensor).state) == 42
                print("DEVELOPER_VBUS reconnect PASS", flush=True)
                assert entry.options["static_refresh_seconds"] == 75
                assert entry.options["structural_refresh_seconds"] == 1200
                boundary = developer_capture_boundary("smoke-actions-stored")
                return
            if phase != "smoke-restart-stored":
                assert await hass.config_entries.async_remove(entry.entry_id)
                assert "resol" not in hass.data.get(DATA_PANELS, {})
    finally:
        try:
            if not stopped:
                await hass.async_stop(force=True)
        finally:
            pacing.close()
            if early_restore:
                Peer.cadence_trace = None
            if communication_prepare:
                Peer.cadence_trace = None
                Peer.paced_wire = None
        # The body returns from individual journeys; persist only after a real
        # successful HA shutdown, never after an assertion or aborted process.
        if boundary is not None:
            if boundary["next_phase"] in (
                "smoke-restoration-stored",
                *FULL_ARCHIVE_CONTINUATIONS,
            ):
                # Check the real durable inventory after HA shutdown, not a
                # test-generated checkpoint. The next process must independently
                # revalidate these observations; history cannot grant authority.
                verify_durable_native_inventory(directory, boundary)
            write_qualification_boundary(directory, boundary)


# Only actual independent peer data and cumulative observations cross the
# bounded upgrade processes. Thread locks, sockets and fault injections do
# not. HA state is persisted exclusively by HA itself.
QUALIFICATION_PEER_FIELDS = (
    "temperature",
    "temperature_parent_vbus",
    "temperature_vbus",
    "module_temperature_packets",
    "module_temperature_vbus",
    "thermal_power",
    "hqm_fields",
    "hqm_power_missing",
    "mode",
    "em_mode",
    "em_speed_control",
    "em_actual_speed",
    "em_present",
    "presence_lookup",
    "module_packet_timestamp",
    "gateway_serial",
    "settings",
    "weekly_words",
    "extra_values",
    "extra_lookups",
    "writes",
    "saves",
    "bulk_saves",
    "sessions",
    "grants",
    "reads",
    "lookups",
    "release_offer_count",
    "redundant_release_commands",
    "temperature_reads",
    "temperature_parent_reads",
    "module_temperature_reads",
    "hqm_reads",
    "hqm_power_lookups",
    "authentication_denials",
)


def qualification_peer_state():
    assert not Peer.owner.locked() and Peer.paced_wire is None
    assert not Peer.deny and not Peer.deny_http and not Peer.deny_http_data
    assert not Peer.failed_release_sessions and not Peer.silent_offers
    assert not Peer.hold_next_offer and not Peer.drop_next_offer
    assert not Peer.deny_offers
    assert not Peer.drop_discovery_response and not Peer.drop_relay_response
    assert not Peer.silence_relay_response and not Peer.release_silence
    assert not Peer.release_other_first and not Peer.release_offer_after_write
    assert Peer.fail_bulk_subindex is None and Peer.refuse_after_save is None
    assert not Peer.temperature_missing and not Peer.temperature_refused
    assert not Peer.relationship_temperatures
    assert not Peer.keep_connected
    assert not Peer.all_packet_timestamps and not Peer.unused_module_commands
    assert not Peer.observed_module_commands
    assert Peer.packet_timestamp is None and Peer.snapshot_timestamp is None
    return {name: getattr(Peer, name) for name in QUALIFICATION_PEER_FIELDS}


def verify_durable_native_inventory(directory, boundary):
    """Read the actual HA-owned native inventory after shutdown."""
    path = directory / ".storage" / f"deltasol.{boundary['entry_id']}.discovery"
    native = json.loads(path.read_text(encoding="utf-8"))["data"]["native_observations"]
    _, address, _, serial = native["controller"]
    saved = {
        f"{serial}_{address:04X}_{row['name']}_configuration"
        for row in native["inventory"]["settings"]
    }
    expected = {uid for uid in boundary["cohort"] if uid.endswith("_configuration")}
    assert expected <= saved, {
        "missing_from_persisted_inventory": sorted(expected - saved),
        "saved_settings": len(saved),
        "expected_settings": len(expected),
    }
    print(
        "DEVELOPER_VBUS durable native inventory PASS "
        f"saved={len(saved)} expected={len(expected)}",
        flush=True,
    )


def write_qualification_boundary(directory, boundary):
    """Persist only real peer observations after the HA owner has stopped."""
    row = {**boundary, "peer": qualification_peer_state()}
    path = directory / "qualification-upgrade-boundary.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(row, sort_keys=True), encoding="utf-8")
    temporary.replace(path)
    print(f"QUALIFICATION_BOUNDARY {row['next_phase']} PASS", flush=True)


def restore_qualification_peer(directory, phase):
    row = json.loads(
        (directory / "qualification-upgrade-boundary.json").read_text(encoding="utf-8")
    )
    assert row["next_phase"] == phase
    state = row["peer"]
    assert set(state) == set(QUALIFICATION_PEER_FIELDS)
    for name in QUALIFICATION_PEER_FIELDS:
        value = state[name]
        if name in ("settings", "weekly_words", "extra_values", "extra_lookups"):
            value = {int(index): data for index, data in value.items()}
        elif name in ("temperature", "thermal_power"):
            value = tuple(value)
        elif name in ("module_temperature_packets", "hqm_fields"):
            value = {key: tuple(data) for key, data in value.items()}
        setattr(Peer, name, value)


def main():
    directory = Path(sys.argv[1])
    phase = sys.argv[2]
    additional_relays()
    additional_configuration()
    if phase in ("smoke-communication-prepare", "smoke-communication"):
        logging.getLogger("custom_components.deltasol").setLevel(logging.DEBUG)
        # A healthy loopback controller with no manual overrides.
        # This is external peer behavior, never a modified integration clock.
        Peer.mode = Peer.em_mode = 2
        # Keep the physical peer's grant timing unchanged across the persisted
        # restart; only the later phase introduces packet timestamps.
        Peer.paced_wire = (0.05, 0.01, 0.05)
    if phase == "smoke-communication":
        # Healthy independent HTTP acquisition must not depend on the exact
        # instant a request intersects a VBus grant. The separate field-paced
        # comparison retains the 2.5s cache/quiet-wire constraint.
        Peer.paced_renewal_gap = None
        # The fixed startup first measures VBus on an untimed HTTP source.
        # Only the later native Automatic transition enables packet timing.
    Peer.persistent_file = directory / "qualification-peer-settings.json"
    Peer.weekly_file = directory / "qualification-peer-weekly.json"
    if Peer.weekly_file.exists():
        Peer.weekly_words = {
            int(index): words
            for index, words in json.loads(
                Peer.weekly_file.read_text(encoding="utf-8")
            ).items()
        }
    if Peer.persistent_file.exists():
        Peer.settings = {
            int(index): value
            for index, value in json.loads(
                Peer.persistent_file.read_text(encoding="utf-8")
            ).items()
        }
    if phase in (
        *UPGRADE_CONTINUATIONS,
        *DEVELOPER_CONTINUATIONS,
        "smoke-restoration-stored",
        "smoke-communication",
    ):
        restore_qualification_peer(directory, phase)
    with (
        ThreadingHTTPServer(("127.0.0.1", 18080), HttpHandler) as http,
        ThreadingHTTPServer(("127.0.0.1", 18081), HttpHandler) as secondary,
        VBusServer(("127.0.0.1", 7053), VBusHandler) as vbus,
        ExitStack() as servers,
    ):
        generic_servers = [
            servers.enter_context(ThreadingHTTPServer(("127.0.0.1", port), HttpHandler))
            for port in GENERIC_GATEWAYS
        ]
        for server in (http, secondary, vbus, *generic_servers):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        if phase.startswith("smoke"):
            asyncio.run(developer_smoke(directory, phase))
        else:
            asyncio.run(qualify(directory, phase))
    print(f"ISOLATED_HA {phase} PASS (controlled loopback protocol peer)")


if __name__ == "__main__":
    main()
