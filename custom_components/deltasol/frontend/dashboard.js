/* RESOL single native HA dashboard. No protocol or business logic here. */
const COPY = {
  en: {overview:"Overview",solar:"Solar",heating:"Heating",hot_water:"Hot water",energy:"Energy",settings:"Settings",engineering:"Engineering",schedule:"Weekly schedules",refresh:"Refresh view",installation:"Installation",all:"All objects",unknown:"Unknown",unavailable:"Unavailable",empty:"No observed capabilities in this view.",error:"Request failed or uncertain. Check the current value.",action_rejected:"Action rejected; no change confirmed.",action_uncertain:"Outcome uncertain. Check the live value before trying again.",action_confirmed_incomplete:"Readback confirmed; follow-up verification incomplete. Check live status.",loading:"Loading RESOL…",apply:"Apply",preview:"Review",cancel:"Cancel",add:"Add interval",remove:"Remove",observed:"Observed and confirmed",submitted:"Submitted; check discovery progress",not_confirmed:"Outcome not confirmed",shared:"Shared program references",no_refs:"No references reported",configure:"Integration settings",configure_help:"Manage dashboard, Engineering access and gateway credentials in native Home Assistant settings.",search:"Search technical evidence",export:"Export redacted diagnostics",diagnostics:"Diagnostics",inventory:"Parameter inventory",none:"No captured parameters",close:"Close",time:"Last updated",start:"Start",end:"End",confirm_schedule:"Review shared effects before saving. Each day is saved independently.",choose:"Choose an object",attention:"Needs attention",ready:"Observed",operation:"Operation",preferences:"Preferences",status:"Status",details:"Details",readonly:"Read only",back:"Back",enabled:"Enabled",select:"Select",on:"On",off:"Off",working:"Working…"},
  nl: {overview:"Overzicht",solar:"Zonne-energie",heating:"Verwarming",hot_water:"Warm water",energy:"Energie",settings:"Instellingen",engineering:"Engineering",schedule:"Weekprogramma’s",refresh:"Weergave vernieuwen",installation:"Installatie",all:"Alle objecten",unknown:"Onbekend",unavailable:"Niet beschikbaar",empty:"Geen waargenomen functies in deze weergave.",error:"Opdracht geweigerd of onzeker. Controleer de actuele waarde.",action_rejected:"Opdracht geweigerd; geen wijziging bevestigd.",action_uncertain:"Uitkomst onzeker. Controleer de actuele waarde voordat je opnieuw probeert.",action_confirmed_incomplete:"Uitlezing bevestigd; vervolgcontrole onvolledig. Controleer de actuele status.",loading:"RESOL laden…",apply:"Toepassen",preview:"Controleren",cancel:"Annuleren",add:"Interval toevoegen",remove:"Verwijderen",observed:"Waargenomen en bevestigd",submitted:"Verstuurd; controleer de voortgang",not_confirmed:"Resultaat niet bevestigd",shared:"Gedeelde programmaverwijzingen",no_refs:"Geen verwijzingen gemeld",configure:"Integratie-instellingen",configure_help:"Beheer dashboard, Engineering en gatewaygegevens in de standaardinstellingen van Home Assistant.",search:"Technische informatie zoeken",export:"Geanonimiseerde diagnose exporteren",diagnostics:"Diagnose",inventory:"Parameterinventaris",none:"Geen parameters vastgelegd",close:"Sluiten",time:"Laatst bijgewerkt",start:"Begin",end:"Einde",confirm_schedule:"Controleer de gedeelde gevolgen voor je opslaat. Elke dag wordt afzonderlijk opgeslagen.",choose:"Kies een object",attention:"Aandacht nodig",ready:"Waargenomen",operation:"Bediening",preferences:"Voorkeuren",status:"Status",details:"Details",readonly:"Alleen lezen",back:"Terug",enabled:"Ingeschakeld",select:"Selecteren",on:"Aan",off:"Uit",working:"Bezig…"},
  fr: {overview:"Vue d’ensemble",solar:"Solaire",heating:"Chauffage",hot_water:"Eau chaude",energy:"Énergie",settings:"Paramètres",engineering:"Ingénierie",schedule:"Programmes hebdomadaires",refresh:"Actualiser la vue",installation:"Installation",all:"Tous les objets",unknown:"Inconnu",unavailable:"Indisponible",empty:"Aucune fonction observée dans cette vue.",error:"Action refusée ou incertaine. Vérifiez la valeur actuelle.",action_rejected:"Action refusée ; aucune modification confirmée.",action_uncertain:"Résultat incertain. Vérifiez la valeur actuelle avant de réessayer.",action_confirmed_incomplete:"Lecture confirmée ; vérification complémentaire incomplète. Vérifiez l’état actuel.",loading:"Chargement de RESOL…",apply:"Appliquer",preview:"Vérifier",cancel:"Annuler",add:"Ajouter une plage",remove:"Supprimer",observed:"Observé et confirmé",submitted:"Envoyé ; vérifiez la progression",not_confirmed:"Résultat non confirmé",shared:"Références du programme partagé",no_refs:"Aucune référence signalée",configure:"Paramètres de l’intégration",configure_help:"Gérez le tableau de bord, l’ingénierie et les accès dans les paramètres natifs de Home Assistant.",search:"Rechercher des données techniques",export:"Exporter le diagnostic expurgé",diagnostics:"Diagnostic",inventory:"Inventaire des paramètres",none:"Aucun paramètre capturé",close:"Fermer",time:"Dernière mise à jour",start:"Début",end:"Fin",confirm_schedule:"Vérifiez les effets partagés avant d’enregistrer. Chaque jour est enregistré séparément.",choose:"Choisir un objet",attention:"Attention requise",ready:"Observé",operation:"Commande",preferences:"Préférences",status:"État",details:"Détails",readonly:"Lecture seule",back:"Retour",enabled:"Activé",select:"Choisir",on:"Activé",off:"Désactivé",working:"En cours…"}
};
const STATUS_COPY = {
  en:{solid_fuel:"Solid-fuel heating",function:"Controller function",store:"Solar store",collector:"Solar collector",circuit:"Heating circuit",heating_function:"Heating function",meter:"Heat meter",solar_function:"Solar function",telemetry_ok:"Gateway connected",generic_controller:"Measurements available; no verified advanced controller profile.",telemetry_bad:"Gateway connection interrupted",catalogue_pending:"Firmware capabilities not yet confirmed",selectors:"Live function discovery",selectors_checked:"Checked",selectors_cached:"Retained from previous discovery",selectors_read:"Live confirmed",selectors_unresolved:"Not resolved",selectors_refused:"Read refused",selectors_mismatch:"Layout mismatch",selectors_pending:"Pending",selectors_wait_controls:"Waiting for control reads",selectors_wait_capture:"Waiting for the current capture",selectors_wait_calibration:"Waiting for communication calibration",selectors_wait_budget:"Waiting for the communication load limit",capture_running:"Scanning",capture_recovering:"Retrying after communication failure",capture_paused:"Paused",capture_incomplete:"Stopped with error",capture_complete:"Complete",capture_pause_requested:"Pause requested",capture_retries:"Retries",capture_retry_delay:"Retry interval (s)",checkpoint:"Historical discovery needs attention; live capabilities are checked separately.",available:"Available",not_confirmed:"Not currently confirmed",controls:"Controls",summary:"Installation status"},
  nl:{solid_fuel:"Vastebrandstofverwarming",function:"Controllerfunctie",store:"Zonneboiler",collector:"Zonnecollector",circuit:"Verwarmingscircuit",heating_function:"Verwarmingsfunctie",meter:"Warmtemeter",solar_function:"Zonnefunctie",telemetry_ok:"Gateway verbonden",generic_controller:"Metingen beschikbaar; geen geverifieerd profiel voor geavanceerde bediening.",telemetry_bad:"Gatewayverbinding onderbroken",catalogue_pending:"Firmwarecapabilities nog niet bevestigd",selectors:"Live functiedetectie",selectors_checked:"Gecontroleerd",selectors_cached:"Bewaard uit eerdere discovery",selectors_read:"Actueel bevestigd",selectors_unresolved:"Niet gevonden",selectors_refused:"Lezen geweigerd",selectors_mismatch:"Layout wijkt af",selectors_pending:"Nog te controleren",selectors_wait_controls:"Wacht op uitlezing van bediening",selectors_wait_capture:"Wacht op de huidige capture",selectors_wait_calibration:"Wacht op communicatiekalibratie",selectors_wait_budget:"Wacht op beschikbare communicatiecapaciteit",capture_running:"Bezig met scannen",capture_recovering:"Opnieuw proberen na communicatiefout",capture_paused:"Gepauzeerd",capture_incomplete:"Gestopt met fout",capture_complete:"Voltooid",capture_pause_requested:"Pauze aangevraagd",capture_retries:"Herhaalpogingen",capture_retry_delay:"Herhaalinterval (s)",checkpoint:"Historische discovery vraagt aandacht; live capabilities worden afzonderlijk gecontroleerd.",available:"Beschikbaar",not_confirmed:"Momenteel niet bevestigd",controls:"Bediening",summary:"Installatiestatus"},
  fr:{solid_fuel:"Chauffage à combustible solide",function:"Fonction du régulateur",store:"Ballon solaire",collector:"Capteur solaire",circuit:"Circuit de chauffage",heating_function:"Fonction de chauffage",meter:"Compteur de chaleur",solar_function:"Fonction solaire",telemetry_ok:"Passerelle connectée",generic_controller:"Mesures disponibles ; aucun profil de commande avancée vérifié.",telemetry_bad:"Connexion à la passerelle interrompue",catalogue_pending:"Fonctions du micrologiciel non confirmées",selectors:"Détection des fonctions en direct",selectors_checked:"Contrôlé",selectors_cached:"Conservé de la détection précédente",selectors_read:"Confirmés en direct",selectors_unresolved:"Non résolu",selectors_refused:"Lecture refusée",selectors_mismatch:"Structure incompatible",selectors_pending:"En attente",selectors_wait_controls:"En attente de la lecture des commandes",selectors_wait_capture:"En attente de la capture en cours",selectors_wait_calibration:"En attente de l’étalonnage de la communication",selectors_wait_budget:"En attente de capacité de communication",capture_running:"Analyse en cours",capture_recovering:"Nouvelle tentative après erreur de communication",capture_paused:"En pause",capture_incomplete:"Arrêt sur erreur",capture_complete:"Terminé",capture_pause_requested:"Pause demandée",capture_retries:"Tentatives",capture_retry_delay:"Intervalle de reprise (s)",checkpoint:"La découverte historique nécessite une vérification ; les fonctions actuelles sont contrôlées séparément.",available:"Disponible",not_confirmed:"Non confirmé actuellement",controls:"Commandes",summary:"État de l’installation"}
};
const ENGINEERING_COPY={en:{live:"Live",capture:"Historical capture",comparison:"Comparison",changes:"changes",transport:"Transport and source evidence",filter:"Filter parameters",readonly:"Not verified writable",object:"Selected object",next:"Next",capture_start:"Start discovery",capture_restart:"Restart discovery",capture_resume:"Resume discovery",capture_pause:"Pause discovery"},nl:{live:"Actueel",capture:"Historische snapshot",comparison:"Vergelijking",changes:"wijzigingen",transport:"Transport en bronbewijs",filter:"Parameters filteren",readonly:"Niet bevestigd schrijfbaar",object:"Geselecteerd object",next:"Volgende",capture_start:"Discovery starten",capture_restart:"Discovery herstarten",capture_resume:"Discovery hervatten",capture_pause:"Discovery pauzeren"},fr:{live:"En direct",capture:"Capture historique",comparison:"Comparaison",changes:"modifications",transport:"Transport et preuves source",filter:"Filtrer les paramètres",readonly:"Écriture non confirmée",object:"Objet sélectionné",next:"Suivant",capture_start:"Démarrer la détection",capture_restart:"Relancer la détection",capture_resume:"Reprendre la détection",capture_pause:"Suspendre la détection"}};
const WEEK_COPY={en:{program:"Weekly program",Mo:"Monday",Di:"Tuesday",Mi:"Wednesday",Do:"Thursday",Fr:"Friday",Sa:"Saturday",So:"Sunday",unsupported:"Structural commissioning and SET/JobParam import are not supported.",no_intervals:"No active intervals",reference:"Known references; full ownership is checked on save."},nl:{program:"Weekprogramma",Mo:"Maandag",Di:"Dinsdag",Mi:"Woensdag",Do:"Donderdag",Fr:"Vrijdag",Sa:"Zaterdag",So:"Zondag",unsupported:"Structurele inbedrijfstelling en SET/JobParam-import worden niet ondersteund.",no_intervals:"Geen actieve intervallen",reference:"Bekende verwijzingen; volledig eigenaarschap wordt bij opslaan gecontroleerd."},fr:{program:"Programme hebdomadaire",Mo:"Lundi",Di:"Mardi",Mi:"Mercredi",Do:"Jeudi",Fr:"Vendredi",Sa:"Samedi",So:"Dimanche",unsupported:"La mise en service structurelle et l’import SET/JobParam ne sont pas pris en charge.",no_intervals:"Aucun intervalle actif",reference:"Références connues ; les liens sont vérifiés lors de l’enregistrement."}};
const OBJECT_COPY={de:{outputs_operation:"Ausgänge und Betrieb",configuration:"Konfiguration"},it:{outputs_operation:"Uscite e funzionamento",configuration:"Configurazione"},en:{outputs_operation:"Outputs & operation",configuration:"Configuration",mode:"Operating mode",target:"Target",configured_activity:"Configured activity",attention:"Needs attention",measurements:"Measurements",controls:"Controls",preferences:"Operating preferences",linked:"Linked weekly programs",unconfirmed:"No confirmed measurement for this object",status:"Status",settings:"Settings",engineering:"Engineering"},nl:{outputs_operation:"Uitgangen & werking",configuration:"Configuratie",mode:"Bedrijfsmodus",target:"Doelwaarde",configured_activity:"Ingestelde activiteit",attention:"Aandacht nodig",measurements:"Metingen",controls:"Bediening",preferences:"Bedrijfsinstellingen",linked:"Gekoppelde weekprogramma’s",unconfirmed:"Geen bevestigde meting voor dit object",status:"Status",settings:"Instellingen",engineering:"Engineering"},fr:{outputs_operation:"Sorties et fonctionnement",configuration:"Configuration",mode:"Mode de fonctionnement",target:"Consigne",configured_activity:"Activité configurée",attention:"Attention requise",measurements:"Mesures",controls:"Commandes",preferences:"Préférences de fonctionnement",linked:"Programmes hebdomadaires liés",unconfirmed:"Aucune mesure confirmée pour cet objet",status:"État",settings:"Paramètres",engineering:"Ingénierie"}};
const LIVE_COPY={en:{sensor_fault:"Sensor error value",input_unconfirmed:"Input not confirmed",module_not_observed:"Module not observed",packet_time:"Packet timestamp",packet_stale:"Gateway packet is stale",field_missing:"Source field not reported",telemetry_unavailable:"Telemetry connection unavailable",parameter_unavailable:"Parameter connection unavailable",requirements_not_confirmed:"Installed function or dependencies not confirmed",last_observed:"Last observed",parameter_pending:"Parameter access not confirmed",day:"24 hours",week:"7 days",month:"30 days",source:"Source and references"},nl:{sensor_fault:"Sensorfoutwaarde",input_unconfirmed:"Ingang niet bevestigd",module_not_observed:"Module niet waargenomen",packet_time:"Packettijdstip",packet_stale:"Gatewaypacket is verouderd",field_missing:"Bronveld niet gemeld",telemetry_unavailable:"Telemetrieverbinding niet beschikbaar",parameter_unavailable:"Parameterverbinding niet beschikbaar",requirements_not_confirmed:"Geïnstalleerde functie of afhankelijkheden niet bevestigd",last_observed:"Laatst waargenomen",parameter_pending:"Parametertoegang niet bevestigd",day:"24 uur",week:"7 dagen",month:"30 dagen",source:"Bron en verwijzingen"},fr:{sensor_fault:"Valeur d’erreur du capteur",input_unconfirmed:"Entrée non confirmée",module_not_observed:"Module non observé",packet_time:"Horodatage du paquet",packet_stale:"Paquet de passerelle périmé",field_missing:"Champ source non transmis",telemetry_unavailable:"Connexion télémétrique indisponible",parameter_unavailable:"Connexion paramètres indisponible",requirements_not_confirmed:"Fonction installée ou dépendances non confirmées",last_observed:"Dernière observation",parameter_pending:"Accès aux paramètres non confirmé",day:"24 heures",week:"7 jours",month:"30 jours",source:"Source et références"}};
const RELATION_COPY={en:{relations:"Native assignments",sensor_reference:"Sensor reference",relay_assignment:"Assigned relay",relay_dependency:"Referenced relay",analog_assignment:"Assigned analogue output",analog_dependency:"Referenced analogue output",native_reference_only:"Native reference; source measurement not confirmed",open_source:"Open source device",assignment_help:"Configured relationships, not proof of an active pump or heat flow."},nl:{relations:"Native toewijzingen",sensor_reference:"Sensorreferentie",relay_assignment:"Toegewezen relais",relay_dependency:"Gerefereerd relais",analog_assignment:"Toegewezen analoge uitgang",analog_dependency:"Gerefereerde analoge uitgang",native_reference_only:"Native referentie; bronmeting niet bevestigd",open_source:"Open bronapparaat",assignment_help:"Ingestelde relaties, geen bewijs van een actieve pomp of warmtestroom."},fr:{relations:"Affectations natives",sensor_reference:"Référence capteur",relay_assignment:"Relais affecté",relay_dependency:"Relais référencé",analog_assignment:"Sortie analogique affectée",analog_dependency:"Sortie analogique référencée",native_reference_only:"Référence native ; mesure source non confirmée",open_source:"Ouvrir l’appareil source",assignment_help:"Relations configurées, sans preuve de pompe active ou de flux thermique."}};
const TASK_COPY={en:{solar_task:"Check collector and store temperatures and solar operation.",heating_task:"Check heating status and adjust the available mode or setpoint.",hot_water_task:"Check hot water status and available operating preferences.",energy_task:"Inspect heat energy, power and related measurements. No inferred totals.",energy_measurements:"Energy and power",other_measurements:"Other measurements",source_measurements:"View other source measurements",domain_settings:"Open operating preferences",domain_schedule:"View linked schedules",no_energy_measurement:"No confirmed energy or power measurement for this selection.",unsupported_native_topology_slot:"Unsupported native topology slot",native_registration_clears_assignment:"Native registration changes hardware assignment",native_input_source_configuration:"Native input source configuration",native_output_assignment_configuration:"Native output assignment configuration",native_function_registry_membership:"Native function registry membership",native_menu_permanently_hidden:"Native menu permanently hidden",manual_override_contract_unverified:"Manual override contract not verified",hydraulic_applicability_review_required:"Hydraulic applicability review required",program_option_review_required:"Program option review required",attention_title:"Needs attention",connection_action:"Check gateway connection and integration settings.",parameter_action:"Check parameter access and allow discovery to recover.",requirements_action:"Check installed function and its prerequisites in Settings or Engineering.",unknown_action:"Check the native source device.",alarm_action:"Inspect the reported condition before changing settings.",view_object:"View object",all_clear:"No current attention items among the visible operational capabilities.",routine_controls:"Daily controls",no_routine_controls:"No confirmed daily control available for this selection.",range_limits:"Allowed range",increment:"Step",not_writable:"Read only or not permitted",back_overview:"All objects",more_preferences:"View all operating preferences"},nl:{solar_task:"Controleer collector- en boilertemperaturen en de werking van de zonne-installatie.",heating_task:"Controleer de verwarming en wijzig de beschikbare modus of gewenste temperatuur.",hot_water_task:"Controleer warm water en de beschikbare bedrijfsinstellingen.",energy_task:"Bekijk gemeten warmte, vermogen en andere metingen. Waarden blijven bij hun bron; geen afgeleide totalen.",energy_measurements:"Energie en vermogen",other_measurements:"Overige metingen",source_measurements:"Bekijk overige bronmetingen",domain_settings:"Open bedrijfsinstellingen",domain_schedule:"Bekijk gekoppelde weekprogramma’s",no_energy_measurement:"Geen bevestigde energie- of vermogensmeting voor deze selectie.",unsupported_native_topology_slot:"Niet ondersteunde topologiepositie",native_registration_clears_assignment:"Native registratie wijzigt hardwaretoewijzing",native_input_source_configuration:"Configuratie van de native ingangsbron",native_output_assignment_configuration:"Configuratie van de native uitgang",native_function_registry_membership:"Registratie van native functie",native_menu_permanently_hidden:"Native menu permanent verborgen",manual_override_contract_unverified:"Handbedieningscontract niet bevestigd",hydraulic_applicability_review_required:"Hydraulische toepasbaarheid nog te beoordelen",program_option_review_required:"Programmaoptie nog te beoordelen",attention_title:"Aandacht nodig",connection_action:"Controleer de gatewayverbinding en integratie-instellingen.",parameter_action:"Controleer parametertoegang en laat functiedetectie herstellen.",requirements_action:"Controleer de geïnstalleerde functie en voorwaarden in Instellingen of Engineering.",unknown_action:"Controleer het native bronapparaat.",alarm_action:"Controleer de gemelde toestand voordat je instellingen wijzigt.",view_object:"Bekijk object",all_clear:"Geen actuele aandachtspunten bij de zichtbare operationele functies.",routine_controls:"Dagelijkse bediening",no_routine_controls:"Geen bevestigde dagelijkse bediening voor deze selectie.",range_limits:"Toegestaan bereik",increment:"Stap",not_writable:"Alleen lezen of geen toestemming",back_overview:"Alle objecten",more_preferences:"Bekijk alle bedrijfsinstellingen"},fr:{solar_task:"Vérifiez les températures des capteurs et ballons et le fonctionnement solaire.",heating_task:"Vérifiez le chauffage et ajustez le mode ou la consigne disponible.",hot_water_task:"Vérifiez l’eau chaude et les préférences de fonctionnement disponibles.",energy_task:"Consultez la chaleur, la puissance et les autres mesures enregistrées. Les valeurs restent liées à leur source ; aucun total déduit.",energy_measurements:"Énergie et puissance",other_measurements:"Autres mesures",source_measurements:"Voir les autres mesures sources",domain_settings:"Ouvrir les réglages de fonctionnement",domain_schedule:"Voir les programmes associés",no_energy_measurement:"Aucune mesure d’énergie ou de puissance confirmée pour cette sélection.",unsupported_native_topology_slot:"Emplacement topologique non pris en charge",native_registration_clears_assignment:"L’enregistrement natif modifie l’affectation matérielle",native_input_source_configuration:"Configuration de la source d’entrée native",native_output_assignment_configuration:"Configuration de la sortie native",native_function_registry_membership:"Enregistrement de la fonction native",native_menu_permanently_hidden:"Menu natif toujours masqué",manual_override_contract_unverified:"Contrat de commande manuelle non vérifié",hydraulic_applicability_review_required:"Applicabilité hydraulique à vérifier",program_option_review_required:"Option du programme à vérifier",attention_title:"Attention requise",connection_action:"Vérifiez la connexion à la passerelle et les paramètres de l’intégration.",parameter_action:"Vérifiez l’accès aux paramètres et laissez la détection se rétablir.",requirements_action:"Vérifiez la fonction installée et ses prérequis dans les paramètres ou l’ingénierie.",unknown_action:"Vérifiez l’appareil source natif.",alarm_action:"Examinez la condition signalée avant de modifier les paramètres.",view_object:"Voir l’objet",all_clear:"Aucun point d’attention actuel parmi les fonctions opérationnelles visibles.",routine_controls:"Commandes quotidiennes",no_routine_controls:"Aucune commande quotidienne confirmée pour cette sélection.",range_limits:"Plage autorisée",increment:"Pas",not_writable:"Lecture seule ou accès non autorisé",back_overview:"Tous les objets",more_preferences:"Voir toutes les préférences"}};
const EVIDENCE_COPY={en:{native_index:"Reference index",live_verified:"Native control currently verified; action rechecks prerequisites",live_capability_not_confirmed:"Live prerequisites not confirmed",catalogue_contract_not_confirmed:"Exact catalogue contract not confirmed",hardware_or_topology_assignment:"Hardware or topology assignment; commissioning scope",existing_relay_owner:"Existing relay control owner",runtime_or_history_preserved:"Runtime or history value; not an operating setting",engineering_or_commissioning_only:"Engineering or commissioning scope",commissioning_or_control_scheme:"Commissioning or control scheme",protection_or_safety_configuration:"Protection or safety configuration",native_operating_contract_unverified:"Operating contract not verified",stale:"Stale; not current"},nl:{native_index:"Referentie-index",live_verified:"Native bediening bevestigd; opdracht controleert voorwaarden opnieuw",live_capability_not_confirmed:"Live voorwaarden niet bevestigd",catalogue_contract_not_confirmed:"Exact cataloguscontract niet bevestigd",hardware_or_topology_assignment:"Hardware- of topologietoewijzing; commissioning",existing_relay_owner:"Bestaande relaisbediening",runtime_or_history_preserved:"Runtime- of historiekwaarde; geen bedrijfsinstelling",engineering_or_commissioning_only:"Engineering of commissioning",commissioning_or_control_scheme:"Commissioning of regelschema",protection_or_safety_configuration:"Beveiligings- of veiligheidsconfiguratie",native_operating_contract_unverified:"Bedrijfscontract niet bevestigd",stale:"Verouderd; niet actueel"},fr:{native_index:"Index de référence",live_verified:"Commande native vérifiée ; prérequis revérifiés lors de l’action",live_capability_not_confirmed:"Prérequis actuels non confirmés",catalogue_contract_not_confirmed:"Contrat exact du catalogue non confirmé",hardware_or_topology_assignment:"Affectation matérielle ou topologique ; mise en service",existing_relay_owner:"Commande de relais existante",runtime_or_history_preserved:"Valeur de fonctionnement ou historique ; pas un réglage",engineering_or_commissioning_only:"Ingénierie ou mise en service",commissioning_or_control_scheme:"Mise en service ou schéma de régulation",protection_or_safety_configuration:"Configuration de protection ou sécurité",native_operating_contract_unverified:"Contrat de fonctionnement non confirmé",stale:"Obsolète ; non actuel"}};
const CONTRACT_COPY={en:{open_native_control:"Open native control",entity_not_exposed:"No readable enabled entity in this dashboard context.",relative_conditions:"Relative conditions (native encoding)",prerequisites:"Native prerequisite references",live_recheck:"Static contract only; live validation is required before changing a value."},nl:{open_native_control:"Open native bediening",entity_not_exposed:"Geen leesbare ingeschakelde entity in deze dashboardcontext.",relative_conditions:"Relatieve voorwaarden (native codering)",prerequisites:"Native vereiste referenties",live_recheck:"Statisch contract; live validatie vereist vóór wijziging."},fr:{open_native_control:"Ouvrir la commande native",entity_not_exposed:"Aucune entité active et lisible dans ce contexte.",relative_conditions:"Conditions relatives (codage natif)",prerequisites:"Références natives requises",live_recheck:"Contrat statique ; validation en direct requise avant modification."}};
const UX_COPY={en:{save:"Save",all_objects:"All objects",selected_object:"Selected object",choose_context:"Choose installation",navigation:"RESOL navigation",unmapped_label:"Setting",technical_status:"Technical status",native_evidence:"Native evidence",focus_object:"Object details",outcome_value:"Confirmed value",capture:"Historical capture",readonly:"Not verified writable"},nl:{save:"Opslaan",all_objects:"Alle objecten",selected_object:"Geselecteerd object",choose_context:"Kies installatie",navigation:"RESOL-navigatie",unmapped_label:"Instelling",technical_status:"Technische status",native_evidence:"Native bronbewijs",focus_object:"Objectdetails",outcome_value:"Bevestigde waarde",capture:"Historische snapshot",readonly:"Niet bevestigd schrijfbaar"},fr:{save:"Enregistrer",all_objects:"Tous les objets",selected_object:"Objet sélectionné",choose_context:"Choisir l’installation",navigation:"Navigation RESOL",unmapped_label:"Réglage",technical_status:"État technique",native_evidence:"Preuves natives",focus_object:"Détails de l’objet",outcome_value:"Valeur confirmée",capture:"Capture historique",readonly:"Écriture non confirmée"}};
const OBSERVATION_COPY={
  en:{last_known:"Last known",refresh_incomplete:"Some settings could not be refreshed",inactive:"Function not active",read_refused:"Controller did not permit reading this setting",layout_mismatch:"Setting layout not confirmed"},
  nl:{last_known:"Laatst gekend",refresh_incomplete:"Sommige instellingen konden niet worden vernieuwd",inactive:"Functie niet actief",read_refused:"Controller weigert deze instelling uit te lezen",layout_mismatch:"Parameterstructuur niet bevestigd"},
  fr:{last_known:"Dernière valeur connue",refresh_incomplete:"Certains réglages n’ont pas pu être actualisés",inactive:"Fonction inactive",read_refused:"Lecture du réglage refusée par le régulateur",layout_mismatch:"Structure du réglage non confirmée"}
};
const OUTPUT_COPY={
  en:{outputs:"Relays & outputs",override:"Manual override active",override_help:"Manual mode can persist after Home Assistant disconnects. Return to Auto after supervised use.",refresh_pending:"Checking installed settings",inspect:"Inspect entity"},
  nl:{outputs:"Relais & uitgangen",override:"Handbediening actief",override_help:"Handbediening kan actief blijven na verlies van Home Assistant. Keer na gecontroleerd gebruik terug naar Auto.",refresh_pending:"Geïnstalleerde instellingen controleren",inspect:"Entiteit inspecteren"},
  fr:{outputs:"Relais et sorties",override:"Commande manuelle active",override_help:"La commande manuelle peut persister après une déconnexion. Revenir en Auto après utilisation surveillée.",refresh_pending:"Vérification des réglages installés",inspect:"Inspecter l’entité"}
};
const CHANGE_COPY={
  en:{changes:"Configuration changes",original:"Original",previous:"Previous",current_value:"Current",undo:"Undo",restore:"Restore original",accept:"Accept changes",change_confirmed:"Changed",change_external:"Changed outside this edit; review current value",change_uncertain:"Previous outcome uncertain; review current value",change_incompatible:"Original context changed",change_unavailable:"Current value unavailable",change_review:"Confirm this reviewed change?",actual_speed:"Actual speed",relay_mode:"Manual mode",actual_unconfirmed:"Actual output not confirmed",return_auto:"Return to Auto"},
  nl:{changes:"Configuratiewijzigingen",original:"Oorspronkelijk",previous:"Vorige",current_value:"Actueel",undo:"Ongedaan maken",restore:"Herstel origineel",accept:"Accepteer wijzigingen",change_confirmed:"Gewijzigd",change_external:"Extern gewijzigd; controleer actuele waarde",change_uncertain:"Vorige uitkomst onzeker; controleer actuele waarde",change_incompatible:"Oorspronkelijk contract gewijzigd",change_unavailable:"Actuele waarde niet beschikbaar",change_review:"Deze gecontroleerde wijziging bevestigen?",actual_speed:"Actueel toerental",relay_mode:"Handbediening",actual_unconfirmed:"Actuele uitgang niet bevestigd",return_auto:"Terug naar Auto"},
  fr:{changes:"Modifications de configuration",original:"Original",previous:"Précédent",current_value:"Actuel",undo:"Annuler la modification",restore:"Restaurer l’original",accept:"Accepter les modifications",change_confirmed:"Modifié",change_external:"Modifié ailleurs ; vérifier la valeur actuelle",change_uncertain:"Résultat incertain ; vérifier la valeur actuelle",change_incompatible:"Contexte original modifié",change_unavailable:"Valeur actuelle indisponible",change_review:"Confirmer cette modification vérifiée ?",actual_speed:"Vitesse réelle",relay_mode:"Commande manuelle",actual_unconfirmed:"Sortie réelle non confirmée",return_auto:"Revenir en Auto"}
};
const DIAGNOSTIC_COPY={"en":{},"nl":{"Minimum polling (0 = automatic)":"Minimaal pollinginterval (0 = automatisch)","Effective polling":"Effectief pollinginterval","Actual request spacing":"Werkelijk aanvraaginterval","Last response":"Laatste responstijd","Average response":"Gemiddelde responstijd","Maximum response":"Maximale responstijd","Successful polls":"Geslaagde polls","Failed polls":"Mislukte polls","Last successful poll":"Laatste geslaagde poll","Last error":"Laatste fout","Recovery reason":"Reden voor herstel","Reported fields":"Gerapporteerde velden","Relevant fields":"Relevante velden","Unobserved module fields":"Niet-waargenomen modulevelden","Cached relevant fields":"Gecachte relevante velden","Maximum reported packet age":"Maximale gerapporteerde pakketleeftijd","Recommended polling":"Aanbevolen pollinginterval","Recommendation evidence":"Bewijs voor aanbeveling","Comparable normal polling windows":"Vergelijkbare normale pollingvensters","Sampled packets":"Bemonsterde pakketten","Renewed packets":"Vernieuwde pakketten","Minimum sampled timestamp advance":"Minimale tijdstempeltoename","Maximum sampled timestamp advance":"Maximale tijdstempeltoename","Module presence":"Aanwezigheid modules","Successful sessions":"Geslaagde sessies","Failed sessions":"Mislukte sessies","TCP connections":"TCP-verbindingen","Reused connections":"Hergebruikte verbindingen","Connection reuse":"Hergebruik verbindingen","Reads":"Leesopdrachten","Lookups":"Opzoekingen","Release failures":"Mislukte busvrijgaven","Max stale HTTP fields (before / after)":"Max. verouderde HTTP-velden (voor / na)","Resync attempts":"Hersynchronisatiepogingen","Last session":"Laatste sessie","Failure phase":"Foutfase","Failure observed":"Fout waargenomen","Session timings":"Sessietijden","Maximum":"Maximum","Last":"Laatste","Periodic":"Periodiek","Next due":"Volgende uitvoering","Wait reason":"Wachtreden","Active samples":"Actieve metingen","Comparable context":"Vergelijkbare context","Comparison evidence":"Vergelijkingsbewijs","Latest benchmark":"Laatste benchmark","Previous benchmark":"Vorige benchmark","Release":"Release","Finished":"Voltooid op","Result":"Resultaat","Stop reason":"Stopreden","Maximum verified batch":"Maximale geverifieerde batch","Batch":"Batch","Passed / samples":"Geslaagd / metingen","Mean (s)":"Gemiddelde (s)","no_previous_report":"Geen vorige meting","workload_not_recorded":"Werklast niet geregistreerd","context_changed":"Context gewijzigd","comparable":"Vergelijkbaar","source_observed":"Bron waargenomen","previously_observed_unavailable":"Eerder waargenomen, nu niet beschikbaar","not_observed":"Niet waargenomen","connected":"Verbonden","connection_error":"Verbindingsfout","empty_snapshot":"Lege momentopname","not_configured":"Niet geconfigureerd","waiting":"Wachtend","current_interval_supported":"Huidig interval ondersteund door metingen","insufficient_comparable_renewal_evidence":"Onvoldoende vergelijkbaar vernieuwingsbewijs"},"fr":{"Minimum polling (0 = automatic)":"Intervalle minimal (0 = automatique)","Effective polling":"Intervalle effectif","Actual request spacing":"Intervalle réel des requêtes","Last response":"Dernier temps de réponse","Average response":"Temps de réponse moyen","Maximum response":"Temps de réponse maximal","Successful polls":"Interrogations réussies","Failed polls":"Interrogations échouées","Last successful poll":"Dernière interrogation réussie","Last error":"Dernière erreur","Recovery reason":"Motif de récupération","Reported fields":"Champs signalés","Relevant fields":"Champs pertinents","Unobserved module fields":"Champs de modules non observés","Cached relevant fields":"Champs pertinents en cache","Maximum reported packet age":"Âge maximal signalé des paquets","Recommended polling":"Intervalle recommandé","Recommendation evidence":"Éléments de recommandation","Comparable normal polling windows":"Fenêtres d’interrogation normales comparables","Sampled packets":"Paquets échantillonnés","Renewed packets":"Paquets renouvelés","Minimum sampled timestamp advance":"Avance minimale d’horodatage","Maximum sampled timestamp advance":"Avance maximale d’horodatage","Module presence":"Présence des modules","Successful sessions":"Sessions réussies","Failed sessions":"Sessions échouées","TCP connections":"Connexions TCP","Reused connections":"Connexions réutilisées","Connection reuse":"Réutilisation des connexions","Reads":"Lectures","Lookups":"Recherches","Release failures":"Échecs de libération","Max stale HTTP fields (before / after)":"Champs HTTP périmés max. (avant / après)","Resync attempts":"Tentatives de resynchronisation","Last session":"Dernière session","Failure phase":"Phase d’échec","Failure observed":"Échec observé","Session timings":"Durées des sessions","Maximum":"Maximum","Last":"Dernier","Periodic":"Périodique","Next due":"Prochaine exécution","Wait reason":"Motif d’attente","Active samples":"Mesures actives","Comparable context":"Contexte comparable","Comparison evidence":"Éléments de comparaison","Latest benchmark":"Dernier test de performance","Previous benchmark":"Test de performance précédent","Release":"Version","Finished":"Terminé le","Result":"Résultat","Stop reason":"Motif d’arrêt","Maximum verified batch":"Lot maximal vérifié","Batch":"Lot","Passed / samples":"Réussies / mesures","Mean (s)":"Moyenne (s)","no_previous_report":"Aucune mesure précédente","workload_not_recorded":"Charge de travail non enregistrée","context_changed":"Contexte modifié","comparable":"Comparable","source_observed":"Source observée","previously_observed_unavailable":"Précédemment observée, indisponible","not_observed":"Non observée","connected":"Connecté","connection_error":"Erreur de connexion","empty_snapshot":"Instantané vide","not_configured":"Non configuré","waiting":"En attente","current_interval_supported":"Intervalle actuel étayé par les mesures","insufficient_comparable_renewal_evidence":"Preuves de renouvellement comparables insuffisantes"}};
const PUBLIC_COPY={
  "de": {
    "overview": "Übersicht",
    "solar": "Solar",
    "heating": "Heizung",
    "hot_water": "Warmwasser",
    "energy": "Energie",
    "settings": "Einstellungen",
    "engineering": "Technik",
    "schedule": "Wochenprogramme",
    "refresh": "Ansicht aktualisieren",
    "installation": "Anlage",
    "all": "Alle Objekte",
    "unknown": "Unbekannt",
    "unavailable": "Nicht verfügbar",
    "empty": "Keine beobachteten Funktionen in dieser Ansicht.",
    "error": "Anfrage fehlgeschlagen oder unklar. Aktuellen Wert prüfen.",
    "action_rejected": "Aktion abgelehnt; keine Änderung bestätigt.",
    "action_uncertain": "Ergebnis unklar. Vor erneutem Versuch den aktuellen Wert prüfen.",
    "action_confirmed_incomplete": "Rücklesung bestätigt; Folgeprüfung unvollständig. Aktuellen Status prüfen.",
    "loading": "RESOL wird geladen…",
    "apply": "Anwenden",
    "preview": "Prüfen",
    "cancel": "Abbrechen",
    "add": "Intervall hinzufügen",
    "remove": "Entfernen",
    "observed": "Beobachtet und bestätigt",
    "submitted": "Angefordert; Fortschritt prüfen",
    "not_confirmed": "Derzeit nicht bestätigt",
    "shared": "Gemeinsame Programmreferenzen",
    "no_refs": "Keine Referenzen gemeldet",
    "configure": "Integrationseinstellungen",
    "configure_help": "Dashboard, Technikzugriff und Gateway-Zugangsdaten in den Home Assistant-Einstellungen verwalten.",
    "search": "Technische Nachweise suchen",
    "export": "Bereinigte Diagnose exportieren",
    "diagnostics": "Diagnose",
    "inventory": "Parameterinventar",
    "none": "Keine erfassten Parameter",
    "close": "Schließen",
    "time": "Letzte Aktualisierung",
    "start": "Start",
    "end": "Ende",
    "confirm_schedule": "Gemeinsame Auswirkungen vor dem Speichern prüfen. Jeder Tag wird einzeln gespeichert.",
    "choose": "Objekt auswählen",
    "attention": "Aufmerksamkeit erforderlich",
    "ready": "Beobachtet",
    "operation": "Betrieb",
    "preferences": "Betriebseinstellungen",
    "status": "Status",
    "details": "Details",
    "readonly": "Schreibzugriff nicht bestätigt",
    "back": "Zurück",
    "enabled": "Aktiviert",
    "select": "Auswählen",
    "on": "Ein",
    "off": "Aus",
    "working": "In Bearbeitung…",
    "solid_fuel": "Festbrennstoffheizung",
    "function": "Reglerfunktion",
    "store": "Solarspeicher",
    "collector": "Solarkollektor",
    "circuit": "Heizkreis",
    "heating_function": "Heizfunktion",
    "meter": "Wärmemengenzähler",
    "solar_function": "Solarfunktion",
    "telemetry_ok": "Gateway verbunden",
    "generic_controller": "Messwerte verfügbar; kein verifiziertes erweitertes Reglerprofil.",
    "telemetry_bad": "Gateway-Verbindung unterbrochen",
    "catalogue_pending": "Firmware-Funktionen noch nicht bestätigt",
    "selectors": "Live-Funktionserkennung",
    "selectors_checked": "Geprüft",
    "selectors_cached": "Aus vorheriger Erfassung übernommen",
    "selectors_read": "Live bestätigt",
    "selectors_unresolved": "Nicht aufgelöst",
    "selectors_refused": "Lesen verweigert",
    "selectors_mismatch": "Layoutabweichung",
    "selectors_pending": "Ausstehend",
    "selectors_wait_controls": "Warten auf das Lesen der Bedienelemente",
    "selectors_wait_capture": "Warten auf die laufende Erfassung",
    "selectors_wait_calibration": "Warten auf Kommunikationskalibrierung",
    "selectors_wait_budget": "Warten auf freie Kommunikationskapazität",
    "capture_running": "Erfassung läuft",
    "capture_recovering": "Erneuter Versuch nach Kommunikationsfehler",
    "capture_paused": "Pausiert",
    "capture_incomplete": "Mit Fehler beendet",
    "capture_complete": "Abgeschlossen",
    "capture_pause_requested": "Pause angefordert",
    "capture_start": "Erfassung starten",
    "capture_restart": "Erfassung neu starten",
    "capture_resume": "Erfassung fortsetzen",
    "capture_pause": "Erfassung pausieren",
    "capture_retries": "Wiederholungen",
    "capture_retry_delay": "Wiederholungsintervall (s)",
    "checkpoint": "Historische Erfassung prüfen; aktuelle Funktionen werden separat geprüft.",
    "available": "Verfügbar",
    "controls": "Bedienung",
    "summary": "Anlagenstatus",
    "live": "Aktuell",
    "capture": "Historische Erfassung",
    "comparison": "Vergleich",
    "changes": "Konfigurationsänderungen",
    "transport": "Transport- und Quellennachweise",
    "filter": "Parameter filtern",
    "object": "Ausgewähltes Objekt",
    "next": "Weiter",
    "program": "Wochenprogramm",
    "Mo": "Montag",
    "Di": "Dienstag",
    "Mi": "Mittwoch",
    "Do": "Donnerstag",
    "Fr": "Freitag",
    "Sa": "Samstag",
    "So": "Sonntag",
    "unsupported": "Strukturelle Inbetriebnahme und SET-/JobParam-Import werden nicht unterstützt.",
    "no_intervals": "Keine aktiven Intervalle",
    "reference": "Bekannte Referenzen; vollständige Zuordnung wird beim Speichern geprüft.",
    "mode": "Betriebsart",
    "target": "Sollwert",
    "configured_activity": "Konfigurierte Aktivität",
    "measurements": "Messwerte",
    "linked": "Verknüpfte Wochenprogramme",
    "unconfirmed": "Kein bestätigter Messwert für dieses Objekt",
    "sensor_fault": "Sensorfehlerwert",
    "input_unconfirmed": "Eingang nicht bestätigt",
    "module_not_observed": "Modul nicht beobachtet",
    "packet_time": "Paketzeitstempel",
    "packet_stale": "Gateway-Paket veraltet",
    "field_missing": "Quellfeld nicht gemeldet",
    "telemetry_unavailable": "Messdatenverbindung nicht verfügbar",
    "parameter_unavailable": "Parameterverbindung nicht verfügbar",
    "requirements_not_confirmed": "Installierte Funktion oder Abhängigkeiten nicht bestätigt",
    "last_observed": "Zuletzt beobachtet",
    "parameter_pending": "Parameterzugriff nicht bestätigt",
    "day": "24 Stunden",
    "week": "7 Tage",
    "month": "30 Tage",
    "source": "Quelle und Referenzen",
    "relations": "Native Zuordnungen",
    "sensor_reference": "Sensorreferenz",
    "relay_assignment": "Zugeordnetes Relais",
    "relay_dependency": "Referenziertes Relais",
    "analog_assignment": "Zugeordneter Analogausgang",
    "analog_dependency": "Referenzierter Analogausgang",
    "native_reference_only": "Native Referenz; Quellmesswert nicht bestätigt",
    "open_source": "Quellgerät öffnen",
    "assignment_help": "Konfigurierte Beziehungen, kein Nachweis einer aktiven Pumpe oder eines Wärmeflusses.",
    "solar_task": "Kollektor- und Speichertemperaturen sowie Solarbetrieb prüfen.",
    "heating_task": "Heizungsstatus prüfen und verfügbare Betriebsart oder Sollwert anpassen.",
    "hot_water_task": "Warmwasserstatus und verfügbare Betriebseinstellungen prüfen.",
    "energy_task": "Wärmeenergie, Leistung und zugehörige Messwerte prüfen. Keine abgeleiteten Summen.",
    "energy_measurements": "Energie und Leistung",
    "other_measurements": "Weitere Messwerte",
    "source_measurements": "Weitere Quellmesswerte anzeigen",
    "domain_settings": "Betriebseinstellungen öffnen",
    "domain_schedule": "Verknüpfte Programme anzeigen",
    "no_energy_measurement": "Kein bestätigter Energie- oder Leistungsmesswert für diese Auswahl.",
    "unsupported_native_topology_slot": "Nicht unterstützter nativer Topologieplatz",
    "native_registration_clears_assignment": "Native Registrierung ändert Hardwarezuordnung",
    "native_input_source_configuration": "Native Eingangsquellenkonfiguration",
    "native_output_assignment_configuration": "Native Ausgangszuordnung",
    "native_function_registry_membership": "Native Funktionsregistrierung",
    "native_menu_permanently_hidden": "Natives Menü dauerhaft ausgeblendet",
    "manual_override_contract_unverified": "Handbedienungsvertrag nicht bestätigt",
    "hydraulic_applicability_review_required": "Hydraulische Anwendbarkeit muss geprüft werden",
    "program_option_review_required": "Programmoption muss geprüft werden",
    "attention_title": "Aufmerksamkeit erforderlich",
    "connection_action": "Gateway-Verbindung und Integrationseinstellungen prüfen.",
    "parameter_action": "Parameterzugriff prüfen und Wiederherstellung abwarten.",
    "requirements_action": "Installierte Funktion und Voraussetzungen in Einstellungen oder Technik prüfen.",
    "unknown_action": "Natives Quellgerät prüfen.",
    "alarm_action": "Gemeldeten Zustand vor Änderungen prüfen.",
    "view_object": "Objekt anzeigen",
    "all_clear": "Keine aktuellen Hinweise bei sichtbaren Betriebsfunktionen.",
    "routine_controls": "Tägliche Bedienung",
    "no_routine_controls": "Keine bestätigte tägliche Bedienung für diese Auswahl.",
    "range_limits": "Zulässiger Bereich",
    "increment": "Schrittweite",
    "not_writable": "Nur lesen oder keine Berechtigung",
    "back_overview": "Alle Objekte",
    "more_preferences": "Alle Betriebseinstellungen anzeigen",
    "native_index": "Referenzindex",
    "live_verified": "Native Bedienung bestätigt; Aktion prüft Voraussetzungen erneut",
    "live_capability_not_confirmed": "Aktuelle Voraussetzungen nicht bestätigt",
    "catalogue_contract_not_confirmed": "Exakter Katalogvertrag nicht bestätigt",
    "hardware_or_topology_assignment": "Hardware- oder Topologiezuordnung; Inbetriebnahme",
    "existing_relay_owner": "Bestehende Relaissteuerung",
    "runtime_or_history_preserved": "Laufzeit- oder Verlaufswert; keine Betriebseinstellung",
    "engineering_or_commissioning_only": "Nur Technik oder Inbetriebnahme",
    "commissioning_or_control_scheme": "Inbetriebnahme oder Regelungsschema",
    "protection_or_safety_configuration": "Schutz- oder Sicherheitskonfiguration",
    "native_operating_contract_unverified": "Betriebsvertrag nicht bestätigt",
    "stale": "Veraltet; nicht aktuell",
    "open_native_control": "Native Bedienung öffnen",
    "entity_not_exposed": "Keine lesbare aktivierte Entität in diesem Kontext.",
    "relative_conditions": "Relative Bedingungen (native Kodierung)",
    "prerequisites": "Native Voraussetzungsreferenzen",
    "live_recheck": "Nur statischer Vertrag; vor einer Änderung ist eine Live-Prüfung erforderlich.",
    "save": "Speichern",
    "all_objects": "Alle Objekte",
    "selected_object": "Ausgewähltes Objekt",
    "choose_context": "Anlage auswählen",
    "navigation": "RESOL-Navigation",
    "unmapped_label": "Einstellung",
    "technical_status": "Technischer Status",
    "native_evidence": "Native Nachweise",
    "focus_object": "Objektdetails",
    "outcome_value": "Bestätigter Wert",
    "last_known": "Zuletzt bekannt",
    "refresh_incomplete": "Einige Einstellungen konnten nicht aktualisiert werden",
    "inactive": "Funktion nicht aktiv",
    "read_refused": "Regler verweigerte das Lesen dieser Einstellung",
    "layout_mismatch": "Einstellungslayout nicht bestätigt",
    "outputs": "Relais und Ausgänge",
    "override": "Handbetrieb aktiv",
    "override_help": "Handbetrieb kann nach Trennung von Home Assistant aktiv bleiben. Nach beaufsichtigter Nutzung auf Auto zurückstellen.",
    "refresh_pending": "Installierte Einstellungen werden geprüft",
    "inspect": "Entität in Home Assistant anzeigen",
    "original": "Ursprünglich",
    "previous": "Vorherig",
    "current_value": "Aktuell",
    "undo": "Rückgängig",
    "restore": "Original wiederherstellen",
    "accept": "Änderungen akzeptieren",
    "change_confirmed": "Geändert",
    "change_external": "Außerhalb dieser Bearbeitung geändert; aktuellen Wert prüfen",
    "change_uncertain": "Vorheriges Ergebnis unklar; aktuellen Wert prüfen",
    "change_incompatible": "Ursprünglicher Kontext geändert",
    "change_unavailable": "Aktueller Wert nicht verfügbar",
    "change_review": "Diese geprüfte Änderung bestätigen?",
    "actual_speed": "Aktuelle Drehzahl",
    "relay_mode": "Handbetrieb",
    "actual_unconfirmed": "Aktueller Ausgang nicht bestätigt",
    "return_auto": "Zurück zu Auto",
    "Minimum polling (0 = automatic)": "Minimales Abfrageintervall (0 = automatisch)",
    "Effective polling": "Effektives Abfrageintervall",
    "Actual request spacing": "Tatsächlicher Anfrageabstand",
    "Last response": "Letzte Antwortzeit",
    "Average response": "Mittlere Antwortzeit",
    "Maximum response": "Maximale Antwortzeit",
    "Successful polls": "Erfolgreiche Abfragen",
    "Failed polls": "Fehlgeschlagene Abfragen",
    "Last successful poll": "Letzte erfolgreiche Abfrage",
    "Last error": "Letzter Fehler",
    "Recovery reason": "Wiederherstellungsgrund",
    "Reported fields": "Gemeldete Felder",
    "Relevant fields": "Relevante Felder",
    "Unobserved module fields": "Nicht beobachtete Modulfelder",
    "Cached relevant fields": "Relevante zwischengespeicherte Felder",
    "Maximum reported packet age": "Maximales gemeldetes Paketalter",
    "Recommended polling": "Empfohlenes Abfrageintervall",
    "Recommendation evidence": "Nachweis der Empfehlung",
    "Comparable normal polling windows": "Vergleichbare normale Abfragefenster",
    "Sampled packets": "Erfasste Pakete",
    "Renewed packets": "Erneuerte Pakete",
    "Minimum sampled timestamp advance": "Minimale gemessene Zeitstempeländerung",
    "Maximum sampled timestamp advance": "Maximale gemessene Zeitstempeländerung",
    "Module presence": "Modulpräsenz",
    "Successful sessions": "Erfolgreiche Sitzungen",
    "Failed sessions": "Fehlgeschlagene Sitzungen",
    "TCP connections": "TCP-Verbindungen",
    "Reused connections": "Wiederverwendete Verbindungen",
    "Connection reuse": "Verbindungswiederverwendung",
    "Reads": "Lesezugriffe",
    "Lookups": "Suchanfragen",
    "Release failures": "Fehler bei Busfreigabe",
    "Resync attempts": "Resynchronisierungsversuche",
    "Last session": "Letzte Sitzung",
    "Failure phase": "Fehlerphase",
    "Failure observed": "Fehler beobachtet",
    "Session timings": "Sitzungszeiten",
    "Maximum": "Maximum",
    "Last": "Letzter",
    "Periodic": "Periodisch",
    "Next due": "Nächster Termin",
    "Wait reason": "Wartegrund",
    "Active samples": "Aktive Messungen",
    "Comparable context": "Vergleichbarer Kontext",
    "Comparison evidence": "Vergleichsnachweis",
    "Latest benchmark": "Letzter Leistungstest",
    "Previous benchmark": "Vorheriger Leistungstest",
    "Release": "Version",
    "Finished": "Abgeschlossen",
    "Result": "Ergebnis",
    "Stop reason": "Abbruchgrund",
    "Maximum verified batch": "Maximal bestätigte Stapelgröße",
    "Batch": "Stapel",
    "Passed / samples": "Erfolgreich / Messungen",
    "Mean (s)": "Mittelwert (s)",
    "no_previous_report": "Kein vorheriger Bericht",
    "workload_not_recorded": "Arbeitslast nicht aufgezeichnet",
    "context_changed": "Kontext geändert",
    "comparable": "Vergleichbar",
    "source_observed": "Quelle beobachtet",
    "previously_observed_unavailable": "Früher beobachtet, jetzt nicht verfügbar",
    "not_observed": "Nicht beobachtet",
    "connected": "Verbunden",
    "connection_error": "Verbindungsfehler",
    "empty_snapshot": "Leere Momentaufnahme",
    "not_configured": "Nicht konfiguriert",
    "waiting": "Wartend",
    "current_interval_supported": "Aktuelles Intervall durch Messungen gestützt",
    "insufficient_comparable_renewal_evidence": "Unzureichende vergleichbare Erneuerungsnachweise"
  },
  "it": {
    "overview": "Panoramica",
    "solar": "Solare",
    "heating": "Riscaldamento",
    "hot_water": "Acqua calda",
    "energy": "Energia",
    "settings": "Impostazioni",
    "engineering": "Tecnica",
    "schedule": "Programmi settimanali",
    "refresh": "Aggiorna vista",
    "installation": "Impianto",
    "all": "Tutti gli oggetti",
    "unknown": "Sconosciuto",
    "unavailable": "Non disponibile",
    "empty": "Nessuna funzione osservata in questa vista.",
    "error": "Richiesta fallita o esito incerto. Verificare il valore attuale.",
    "action_rejected": "Azione rifiutata; nessuna modifica confermata.",
    "action_uncertain": "Esito incerto. Verificare il valore attuale prima di riprovare.",
    "action_confirmed_incomplete": "Lettura confermata; verifica successiva incompleta. Controllare lo stato attuale.",
    "loading": "Caricamento RESOL…",
    "apply": "Applica",
    "preview": "Verifica",
    "cancel": "Annulla",
    "add": "Aggiungi intervallo",
    "remove": "Rimuovi",
    "observed": "Osservato e confermato",
    "submitted": "Richiesto; verificare l'avanzamento",
    "not_confirmed": "Attualmente non confermato",
    "shared": "Riferimenti al programma condiviso",
    "no_refs": "Nessun riferimento segnalato",
    "configure": "Impostazioni integrazione",
    "configure_help": "Gestire dashboard, accesso tecnico e credenziali gateway nelle impostazioni di Home Assistant.",
    "search": "Cerca evidenze tecniche",
    "export": "Esporta diagnostica anonimizzata",
    "diagnostics": "Diagnostica",
    "inventory": "Inventario parametri",
    "none": "Nessun parametro acquisito",
    "close": "Chiudi",
    "time": "Ultimo aggiornamento",
    "start": "Inizio",
    "end": "Fine",
    "confirm_schedule": "Verificare gli effetti condivisi prima del salvataggio. Ogni giorno viene salvato separatamente.",
    "choose": "Scegli un oggetto",
    "attention": "Richiede attenzione",
    "ready": "Osservato",
    "operation": "Funzionamento",
    "preferences": "Preferenze operative",
    "status": "Stato",
    "details": "Dettagli",
    "readonly": "Scrittura non verificata",
    "back": "Indietro",
    "enabled": "Abilitato",
    "select": "Seleziona",
    "on": "Acceso",
    "off": "Spento",
    "working": "In corso…",
    "solid_fuel": "Riscaldamento a combustibile solido",
    "function": "Funzione del regolatore",
    "store": "Accumulo solare",
    "collector": "Collettore solare",
    "circuit": "Circuito di riscaldamento",
    "heating_function": "Funzione riscaldamento",
    "meter": "Contatore di calore",
    "solar_function": "Funzione solare",
    "telemetry_ok": "Gateway connesso",
    "generic_controller": "Misure disponibili; nessun profilo avanzato del regolatore verificato.",
    "telemetry_bad": "Connessione gateway interrotta",
    "catalogue_pending": "Funzioni firmware non ancora confermate",
    "selectors": "Rilevamento funzioni in tempo reale",
    "selectors_checked": "Verificati",
    "selectors_cached": "Conservati dalla rilevazione precedente",
    "selectors_read": "Confermati in tempo reale",
    "selectors_unresolved": "Non risolti",
    "selectors_refused": "Lettura rifiutata",
    "selectors_mismatch": "Layout non corrispondente",
    "selectors_pending": "In attesa",
    "selectors_wait_controls": "In attesa della lettura dei comandi",
    "selectors_wait_capture": "In attesa dell’acquisizione in corso",
    "selectors_wait_calibration": "In attesa della calibrazione della comunicazione",
    "selectors_wait_budget": "In attesa di capacità di comunicazione",
    "capture_running": "Acquisizione in corso",
    "capture_recovering": "Nuovo tentativo dopo errore di comunicazione",
    "capture_paused": "In pausa",
    "capture_incomplete": "Interrotto con errore",
    "capture_complete": "Completato",
    "capture_pause_requested": "Pausa richiesta",
    "capture_start": "Avvia rilevamento",
    "capture_restart": "Riavvia rilevamento",
    "capture_resume": "Riprendi rilevamento",
    "capture_pause": "Sospendi rilevamento",
    "capture_retries": "Tentativi",
    "capture_retry_delay": "Intervallo tra tentativi (s)",
    "checkpoint": "Verificare l'acquisizione storica; le funzioni attuali sono verificate separatamente.",
    "available": "Disponibile",
    "controls": "Comandi",
    "summary": "Stato impianto",
    "live": "Attuale",
    "capture": "Acquisizione storica",
    "comparison": "Confronto",
    "changes": "Modifiche configurazione",
    "transport": "Evidenze di trasporto e origine",
    "filter": "Filtra parametri",
    "object": "Oggetto selezionato",
    "next": "Avanti",
    "program": "Programma settimanale",
    "Mo": "Lunedì",
    "Di": "Martedì",
    "Mi": "Mercoledì",
    "Do": "Giovedì",
    "Fr": "Venerdì",
    "Sa": "Sabato",
    "So": "Domenica",
    "unsupported": "Messa in servizio strutturale e importazione SET/JobParam non supportate.",
    "no_intervals": "Nessun intervallo attivo",
    "reference": "Riferimenti noti; tutte le assegnazioni vengono verificate al salvataggio.",
    "mode": "Modalità operativa",
    "target": "Valore obiettivo",
    "configured_activity": "Attività configurata",
    "measurements": "Misure",
    "linked": "Programmi settimanali collegati",
    "unconfirmed": "Nessuna misura confermata per questo oggetto",
    "sensor_fault": "Valore di errore sensore",
    "input_unconfirmed": "Ingresso non confermato",
    "module_not_observed": "Modulo non osservato",
    "packet_time": "Timestamp del pacchetto",
    "packet_stale": "Pacchetto gateway obsoleto",
    "field_missing": "Campo sorgente non segnalato",
    "telemetry_unavailable": "Connessione telemetria non disponibile",
    "parameter_unavailable": "Connessione parametri non disponibile",
    "requirements_not_confirmed": "Funzione installata o dipendenze non confermate",
    "last_observed": "Ultima osservazione",
    "parameter_pending": "Accesso parametri non confermato",
    "day": "24 ore",
    "week": "7 giorni",
    "month": "30 giorni",
    "source": "Origine e riferimenti",
    "relations": "Assegnazioni native",
    "sensor_reference": "Riferimento sensore",
    "relay_assignment": "Relè assegnato",
    "relay_dependency": "Relè di riferimento",
    "analog_assignment": "Uscita analogica assegnata",
    "analog_dependency": "Uscita analogica di riferimento",
    "native_reference_only": "Riferimento nativo; misura sorgente non confermata",
    "open_source": "Apri dispositivo sorgente",
    "assignment_help": "Relazioni configurate, non prova di pompa attiva o flusso termico.",
    "solar_task": "Verificare temperature di collettore e accumulo e funzionamento solare.",
    "heating_task": "Verificare lo stato del riscaldamento e regolare modalità o setpoint disponibili.",
    "hot_water_task": "Verificare stato acqua calda e preferenze operative disponibili.",
    "energy_task": "Esaminare energia termica, potenza e misure correlate. Nessun totale dedotto.",
    "energy_measurements": "Energia e potenza",
    "other_measurements": "Altre misure",
    "source_measurements": "Mostra altre misure sorgente",
    "domain_settings": "Apri preferenze operative",
    "domain_schedule": "Mostra programmi collegati",
    "no_energy_measurement": "Nessuna misura di energia o potenza confermata per questa selezione.",
    "unsupported_native_topology_slot": "Posizione topologica nativa non supportata",
    "native_registration_clears_assignment": "La registrazione nativa modifica l'assegnazione hardware",
    "native_input_source_configuration": "Configurazione nativa della sorgente di ingresso",
    "native_output_assignment_configuration": "Configurazione nativa dell'assegnazione uscita",
    "native_function_registry_membership": "Appartenenza al registro funzioni nativo",
    "native_menu_permanently_hidden": "Menu nativo permanentemente nascosto",
    "manual_override_contract_unverified": "Contratto comando manuale non verificato",
    "hydraulic_applicability_review_required": "Verifica dell'applicabilità idraulica necessaria",
    "program_option_review_required": "Verifica dell'opzione programma necessaria",
    "attention_title": "Richiede attenzione",
    "connection_action": "Verificare connessione gateway e impostazioni integrazione.",
    "parameter_action": "Verificare accesso parametri e attendere il ripristino.",
    "requirements_action": "Verificare funzione installata e prerequisiti in Impostazioni o Tecnica.",
    "unknown_action": "Verificare il dispositivo sorgente nativo.",
    "alarm_action": "Esaminare la condizione segnalata prima di modificare le impostazioni.",
    "view_object": "Mostra oggetto",
    "all_clear": "Nessuna segnalazione attuale tra le funzioni operative visibili.",
    "routine_controls": "Comandi quotidiani",
    "no_routine_controls": "Nessun comando quotidiano confermato per questa selezione.",
    "range_limits": "Intervallo consentito",
    "increment": "Incremento",
    "not_writable": "Sola lettura o non autorizzato",
    "back_overview": "Tutti gli oggetti",
    "more_preferences": "Mostra tutte le preferenze operative",
    "native_index": "Indice di riferimento",
    "live_verified": "Comando nativo verificato; l'azione ricontrolla i prerequisiti",
    "live_capability_not_confirmed": "Prerequisiti attuali non confermati",
    "catalogue_contract_not_confirmed": "Contratto esatto del catalogo non confermato",
    "hardware_or_topology_assignment": "Assegnazione hardware o topologica; messa in servizio",
    "existing_relay_owner": "Controllo relè esistente",
    "runtime_or_history_preserved": "Valore di runtime o storico; non un'impostazione operativa",
    "engineering_or_commissioning_only": "Solo tecnica o messa in servizio",
    "commissioning_or_control_scheme": "Messa in servizio o schema di regolazione",
    "protection_or_safety_configuration": "Configurazione di protezione o sicurezza",
    "native_operating_contract_unverified": "Contratto operativo non verificato",
    "stale": "Obsoleto; non attuale",
    "open_native_control": "Apri comando nativo",
    "entity_not_exposed": "Nessuna entità leggibile e abilitata in questo contesto.",
    "relative_conditions": "Condizioni relative (codifica nativa)",
    "prerequisites": "Riferimenti ai prerequisiti nativi",
    "live_recheck": "Solo contratto statico; verifica attuale necessaria prima di modificare il valore.",
    "save": "Salva",
    "all_objects": "Tutti gli oggetti",
    "selected_object": "Oggetto selezionato",
    "choose_context": "Scegli impianto",
    "navigation": "Navigazione RESOL",
    "unmapped_label": "Impostazione",
    "technical_status": "Stato tecnico",
    "native_evidence": "Evidenze native",
    "focus_object": "Dettagli oggetto",
    "outcome_value": "Valore confermato",
    "last_known": "Ultimo valore noto",
    "refresh_incomplete": "Impossibile aggiornare alcune impostazioni",
    "inactive": "Funzione non attiva",
    "read_refused": "Il regolatore ha rifiutato la lettura di questa impostazione",
    "layout_mismatch": "Layout impostazione non confermato",
    "outputs": "Relè e uscite",
    "override": "Comando manuale attivo",
    "override_help": "Il comando manuale può restare attivo dopo la disconnessione di Home Assistant. Ripristinare Auto dopo l'uso supervisionato.",
    "refresh_pending": "Verifica impostazioni installate",
    "inspect": "Ispeziona entità in Home Assistant",
    "original": "Originale",
    "previous": "Precedente",
    "current_value": "Attuale",
    "undo": "Annulla modifica",
    "restore": "Ripristina originale",
    "accept": "Accetta modifiche",
    "change_confirmed": "Modificato",
    "change_external": "Modificato al di fuori di questa modifica; verificare valore attuale",
    "change_uncertain": "Esito precedente incerto; verificare valore attuale",
    "change_incompatible": "Contesto originale modificato",
    "change_unavailable": "Valore attuale non disponibile",
    "change_review": "Confermare questa modifica verificata?",
    "actual_speed": "Velocità effettiva",
    "relay_mode": "Modalità manuale",
    "actual_unconfirmed": "Uscita attuale non confermata",
    "return_auto": "Torna ad Auto",
    "Minimum polling (0 = automatic)": "Intervallo minimo (0 = automatico)",
    "Effective polling": "Intervallo di polling effettivo",
    "Actual request spacing": "Intervallo effettivo tra richieste",
    "Last response": "Ultimo tempo di risposta",
    "Average response": "Tempo medio di risposta",
    "Maximum response": "Tempo massimo di risposta",
    "Successful polls": "Polling riusciti",
    "Failed polls": "Polling falliti",
    "Last successful poll": "Ultimo polling riuscito",
    "Last error": "Ultimo errore",
    "Recovery reason": "Motivo del ripristino",
    "Reported fields": "Campi segnalati",
    "Relevant fields": "Campi rilevanti",
    "Unobserved module fields": "Campi dei moduli non osservati",
    "Cached relevant fields": "Campi rilevanti in cache",
    "Maximum reported packet age": "Età massima dei pacchetti segnalati",
    "Recommended polling": "Intervallo di polling consigliato",
    "Recommendation evidence": "Evidenze della raccomandazione",
    "Comparable normal polling windows": "Finestre di polling normali confrontabili",
    "Sampled packets": "Pacchetti campionati",
    "Renewed packets": "Pacchetti rinnovati",
    "Minimum sampled timestamp advance": "Incremento minimo del timestamp campionato",
    "Maximum sampled timestamp advance": "Incremento massimo del timestamp campionato",
    "Module presence": "Presenza moduli",
    "Successful sessions": "Sessioni riuscite",
    "Failed sessions": "Sessioni fallite",
    "TCP connections": "Connessioni TCP",
    "Reused connections": "Connessioni riutilizzate",
    "Connection reuse": "Riutilizzo connessioni",
    "Reads": "Letture",
    "Lookups": "Ricerche",
    "Release failures": "Errori di rilascio bus",
    "Resync attempts": "Tentativi di risincronizzazione",
    "Last session": "Ultima sessione",
    "Failure phase": "Fase di errore",
    "Failure observed": "Errore osservato",
    "Session timings": "Tempi di sessione",
    "Maximum": "Massimo",
    "Last": "Ultimo",
    "Periodic": "Periodico",
    "Next due": "Prossima esecuzione",
    "Wait reason": "Motivo dell'attesa",
    "Active samples": "Misurazioni attive",
    "Comparable context": "Contesto confrontabile",
    "Comparison evidence": "Evidenza del confronto",
    "Latest benchmark": "Ultimo test prestazioni",
    "Previous benchmark": "Test prestazioni precedente",
    "Release": "Versione",
    "Finished": "Completato",
    "Result": "Risultato",
    "Stop reason": "Motivo dell'arresto",
    "Maximum verified batch": "Dimensione massima del lotto verificato",
    "Batch": "Lotto",
    "Passed / samples": "Riusciti / misurazioni",
    "Mean (s)": "Media (s)",
    "no_previous_report": "Nessun rapporto precedente",
    "workload_not_recorded": "Carico di lavoro non registrato",
    "context_changed": "Contesto modificato",
    "comparable": "Confrontabile",
    "source_observed": "Sorgente osservata",
    "previously_observed_unavailable": "Osservato in precedenza, ora non disponibile",
    "not_observed": "Non osservato",
    "connected": "Connesso",
    "connection_error": "Errore di connessione",
    "empty_snapshot": "Snapshot vuoto",
    "not_configured": "Non configurato",
    "waiting": "In attesa",
    "current_interval_supported": "Intervallo attuale supportato dalle misure",
    "insufficient_comparable_renewal_evidence": "Evidenze di rinnovo confrontabili insufficienti"
  }
};
const CALIBRATION_COPY={
  "en": {"http_coverage_degraded":"HTTP source coverage deteriorated","http_calibration":"HTTP calibration in progress"},
  "nl": {
    "Release deadline or confirmation issues": "Busvrijgave: deadline- of bevestigingsproblemen",
    "Release deadline misses": "Gemiste vrijgavedeadlines",
    "Unconfirmed releases": "Onbevestigde vrijgaven",
    "Release recoveries": "Herstelde vrijgaven",
    "Last session outcome": "Laatste sessieresultaat",
    "release_deadline_missed": "Vrijgavedeadline gemist",
    "Error rate": "Foutpercentage",
    "Recent error rate": "Recent foutpercentage",
    "Recent attempts": "Recente pogingen",
    "Calibration": "Herkalibratie",
    "Effective communication load": "Effectieve communicatiebelasting",
    "Benchmark communication load": "Gemeten benchmarkbelasting",
    "Operating refresh target": "Doelinterval operationele verversing",
    "Coordinator refresh interval": "Verversingsinterval coordinator",
    "Latest attempt applied": "Laatste poging toegepast",
    "Rejected profile": "Afgewezen profiel",
    "awaiting_renewal": "Wacht op nieuwe meetgegevens",
    "awaiting_http_renewal": "Wacht op vernieuwde HTTP-meetgegevens",
    "http_renewal_timeout": "Geen tijdig bewijs van HTTP-vernieuwing",
    "http_calibration": "HTTP-afstemming bezig",
    "http_coverage_degraded": "HTTP-brondekking verslechterd",
    "profile_verified": "Profiel geverifieerd",
    "retained_profile": "Eerder profiel behouden",
    "insufficient_timing_evidence": "Onvoldoende timingbewijs",
    "deferred": "Uitgesteld",
    "Communication load": "Communicatiebelasting",
    "Maximum communication load": "Maximale communicatiebelasting",
    "Load observation window": "Meetvenster belasting",
    "Own grant time": "Eigen granttijd",
    "Last recalibration": "Laatste herkalibratie",
    "Last verified profile": "Laatst geverifieerd profiel",
    "Next recalibration": "Volgende herkalibratie",
    "Previous verified polling": "Vorig geverifieerd pollinginterval",
    "Last calibration result": "Laatste herkalibratieresultaat",
    "Effective cooldown": "Effectieve cooldown",
    "Effective background gap": "Effectieve achtergrondpauze",
    "TCP idle timeout": "TCP-idletimeout",
    "Effective batch limit": "Effectieve batchlimiet",
    "Completed attempts": "Afgeronde pogingen",
    "Recent failures": "Recente fouten",
    "Recent window start": "Begin recent meetvenster",
    "Recent window end": "Einde recent meetvenster",
    "Batch limit source": "Bron batchlimiet",
    "measured": "Gemeten",
    "default": "Standaard"
  },
  "fr": {
    "Release deadline or confirmation issues": "Problèmes de délai ou de confirmation de libération",
    "Release deadline misses": "Délais de libération dépassés",
    "Unconfirmed releases": "Libérations non confirmées",
    "Release recoveries": "Libérations récupérées",
    "Last session outcome": "Résultat de la dernière session",
    "release_deadline_missed": "Délai de libération dépassé",
    "Error rate": "Taux d’erreur",
    "Recent error rate": "Taux d’erreur récent",
    "Recent attempts": "Tentatives récentes",
    "Calibration": "Étalonnage",
    "Effective communication load": "Charge de communication effective",
    "Benchmark communication load": "Charge mesurée du benchmark",
    "Operating refresh target": "Intervalle cible de rafraîchissement opérationnel",
    "Coordinator refresh interval": "Intervalle de rafraîchissement du coordinateur",
    "Latest attempt applied": "Dernière tentative appliquée",
    "Rejected profile": "Profil rejeté",
    "awaiting_renewal": "En attente de nouvelles mesures",
    "awaiting_http_renewal": "En attente de mesures HTTP renouvelées",
    "http_renewal_timeout": "Renouvellement HTTP non confirmé dans le délai",
    "http_calibration": "Ajustement HTTP en cours",
    "http_coverage_degraded": "Couverture des sources HTTP dégradée",
    "profile_verified": "Profil vérifié",
    "retained_profile": "Profil précédent conservé",
    "insufficient_timing_evidence": "Mesures de temporisation insuffisantes",
    "deferred": "Reporté",
    "Communication load": "Charge de communication",
    "Maximum communication load": "Charge de communication maximale",
    "Load observation window": "Fenêtre de mesure",
    "Own grant time": "Durée des accès propres",
    "Last recalibration": "Dernier étalonnage",
    "Last verified profile": "Dernier profil vérifié",
    "Next recalibration": "Prochain étalonnage",
    "Previous verified polling": "Intervalle précédent vérifié",
    "Last calibration result": "Dernier résultat de l’étalonnage",
    "Effective cooldown": "Pause effective",
    "Effective background gap": "Pause de fond effective",
    "TCP idle timeout": "Délai TCP inactif",
    "Effective batch limit": "Limite de lot effective",
    "Completed attempts": "Tentatives terminées",
    "Recent failures": "Échecs récents",
    "Recent window start": "Début de la fenêtre récente",
    "Recent window end": "Fin de la fenêtre récente",
    "Batch limit source": "Source de la limite de lot",
    "measured": "Mesuré",
    "default": "Par défaut"
  },
  "de": {
    "Release deadline or confirmation issues": "Freigabe: Frist- oder Bestätigungsprobleme",
    "Release deadline misses": "Verpasste Freigabefristen",
    "Unconfirmed releases": "Unbestätigte Freigaben",
    "Release recoveries": "Wiederhergestellte Freigaben",
    "Last session outcome": "Ergebnis der letzten Sitzung",
    "release_deadline_missed": "Freigabefrist überschritten",
    "Error rate": "Fehlerrate",
    "Recent error rate": "Aktuelle Fehlerrate",
    "Recent attempts": "Letzte Versuche",
    "Calibration": "Kalibrierung",
    "Effective communication load": "Effektive Kommunikationslast",
    "Benchmark communication load": "Gemessene Benchmark-Last",
    "Operating refresh target": "Zielintervall für Betriebswerte",
    "Coordinator refresh interval": "Aktualisierungsintervall des Koordinators",
    "Latest attempt applied": "Letzter Versuch angewendet",
    "Rejected profile": "Abgelehntes Profil",
    "awaiting_renewal": "Warten auf neue Messwerte",
    "awaiting_http_renewal": "Warten auf erneuerte HTTP-Messwerte",
    "http_renewal_timeout": "HTTP-Erneuerung nicht rechtzeitig bestätigt",
    "http_calibration": "HTTP-Abstimmung läuft",
    "http_coverage_degraded": "HTTP-Quellenabdeckung verschlechtert",
    "profile_verified": "Profil geprüft",
    "retained_profile": "Vorheriges Profil beibehalten",
    "insufficient_timing_evidence": "Unzureichende Zeitmessungen",
    "deferred": "Zurückgestellt",
    "Communication load": "Kommunikationslast",
    "Maximum communication load": "Maximale Kommunikationslast",
    "Load observation window": "Lastmessfenster",
    "Own grant time": "Eigene Zugriffszeit",
    "Last recalibration": "Letzte Kalibrierung",
    "Last verified profile": "Letztes geprüftes Profil",
    "Next recalibration": "Nächste Kalibrierung",
    "Previous verified polling": "Vorheriges geprüftes Abfrageintervall",
    "Last calibration result": "Letztes Kalibrierungsergebnis",
    "Effective cooldown": "Effektive Wartezeit",
    "Effective background gap": "Effektive Hintergrundpause",
    "TCP idle timeout": "TCP-Leerlaufzeit",
    "Effective batch limit": "Effektive Stapelgrenze",
    "Completed attempts": "Abgeschlossene Versuche",
    "Recent failures": "Letzte Fehler",
    "Recent window start": "Beginn des aktuellen Messfensters",
    "Recent window end": "Ende des aktuellen Messfensters",
    "Batch limit source": "Quelle der Stapelgrenze",
    "measured": "Gemessen",
    "default": "Standard"
  },
  "it": {
    "Release deadline or confirmation issues": "Problemi di scadenza o conferma del rilascio",
    "Release deadline misses": "Scadenze di rilascio superate",
    "Unconfirmed releases": "Rilasci non confermati",
    "Release recoveries": "Rilasci recuperati",
    "Last session outcome": "Esito ultima sessione",
    "release_deadline_missed": "Scadenza di rilascio superata",
    "Error rate": "Tasso di errore",
    "Recent error rate": "Tasso di errore recente",
    "Recent attempts": "Tentativi recenti",
    "Calibration": "Calibrazione",
    "Effective communication load": "Carico di comunicazione effettivo",
    "Benchmark communication load": "Carico misurato del benchmark",
    "Operating refresh target": "Intervallo obiettivo di aggiornamento operativo",
    "Coordinator refresh interval": "Intervallo di aggiornamento del coordinatore",
    "Latest attempt applied": "Ultimo tentativo applicato",
    "Rejected profile": "Profilo rifiutato",
    "awaiting_renewal": "In attesa di nuove misure",
    "awaiting_http_renewal": "In attesa di misure HTTP aggiornate",
    "http_renewal_timeout": "Rinnovo HTTP non confermato entro il limite",
    "http_calibration": "Calibrazione HTTP in corso",
    "http_coverage_degraded": "Copertura delle sorgenti HTTP degradata",
    "profile_verified": "Profilo verificato",
    "retained_profile": "Profilo precedente mantenuto",
    "insufficient_timing_evidence": "Misure temporali insufficienti",
    "deferred": "Rinviato",
    "Communication load": "Carico di comunicazione",
    "Maximum communication load": "Carico massimo di comunicazione",
    "Load observation window": "Finestra di misura",
    "Own grant time": "Durata degli accessi propri",
    "Last recalibration": "Ultima calibrazione",
    "Last verified profile": "Ultimo profilo verificato",
    "Next recalibration": "Prossima calibrazione",
    "Previous verified polling": "Intervallo precedente verificato",
    "Last calibration result": "Ultimo risultato della calibrazione",
    "Effective cooldown": "Pausa effettiva",
    "Effective background gap": "Pausa in background effettiva",
    "TCP idle timeout": "Timeout TCP inattivo",
    "Effective batch limit": "Limite batch effettivo",
    "Completed attempts": "Tentativi completati",
    "Recent failures": "Errori recenti",
    "Recent window start": "Inizio finestra recente",
    "Recent window end": "Fine finestra recente",
    "Batch limit source": "Origine del limite batch",
    "measured": "Misurato",
    "default": "Predefinito"
  }
};
const MENU_COPY={en:{ha_menu:"Open Home Assistant menu"},nl:{ha_menu:"Open Home Assistant-menu"},fr:{ha_menu:"Ouvrir le menu Home Assistant"},de:{ha_menu:"Home Assistant-Menü öffnen"},it:{ha_menu:"Apri il menu Home Assistant"}};
const BACKUP_COPY = {
  "en": {
    "backup_download": "Download settings snapshot",
    "backup_compare": "Compare native SET",
    "backup_running": "Preparing configuration snapshot…",
    "backup_done": "Configuration snapshot downloaded. Observed words",
    "backup_compare_done": "SET comparison downloaded. Changed / not observed",
    "backup_notice": "Captured configuration only; not a complete native recovery backup.",
    "backup_error": "Invalid SET file or configuration capture unavailable."
  },
  "nl": {
    "backup_download": "Instellingensnapshot downloaden",
    "backup_compare": "Native SET vergelijken",
    "backup_running": "Configuratiesnapshot voorbereiden…",
    "backup_done": "Configuratiesnapshot gedownload. Waargenomen woorden",
    "backup_compare_done": "SET-vergelijking gedownload. Gewijzigd / niet waargenomen",
    "backup_notice": "Vastgelegde configuratie; geen volledige native herstelbackup.",
    "backup_error": "Ongeldig SET-bestand of configuratiecapture niet beschikbaar."
  },
  "fr": {
    "backup_download": "Télécharger la configuration capturée",
    "backup_compare": "Comparer un fichier SET",
    "backup_running": "Préparation de la configuration…",
    "backup_done": "Configuration téléchargée. Mots observés",
    "backup_compare_done": "Comparaison SET téléchargée. Modifiés / non observés",
    "backup_notice": "Configuration capturée ; pas une sauvegarde native de restauration complète.",
    "backup_error": "Fichier SET invalide ou capture indisponible."
  },
  "de": {
    "backup_download": "Konfigurationssnapshot herunterladen",
    "backup_compare": "Native SET vergleichen",
    "backup_running": "Konfigurationssnapshot wird erstellt…",
    "backup_done": "Konfigurationssnapshot heruntergeladen. Erfasste Wörter",
    "backup_compare_done": "SET-Vergleich heruntergeladen. Geändert / nicht erfasst",
    "backup_notice": "Erfasste Konfiguration; keine vollständige native Wiederherstellungssicherung.",
    "backup_error": "Ungültige SET-Datei oder Konfigurationserfassung nicht verfügbar."
  },
  "it": {
    "backup_download": "Scarica configurazione acquisita",
    "backup_compare": "Confronta file SET nativo",
    "backup_running": "Preparazione della configurazione…",
    "backup_done": "Configurazione scaricata. Parole osservate",
    "backup_compare_done": "Confronto SET scaricato. Modificati / non osservati",
    "backup_notice": "Configurazione acquisita; non un backup nativo completo di ripristino.",
    "backup_error": "File SET non valido o acquisizione non disponibile."
  }
};
const RECOVERY_COPY={en:{requested_mode_observed_after_recovery:"Requested mode observed after recovery",different_mode_observed_after_recovery:"Different mode observed after recovery"},nl:{requested_mode_observed_after_recovery:"Gevraagde modus waargenomen na herstel",different_mode_observed_after_recovery:"Andere modus waargenomen na herstel"},fr:{requested_mode_observed_after_recovery:"Mode demandé observé après récupération",different_mode_observed_after_recovery:"Autre mode observé après récupération"},de:{requested_mode_observed_after_recovery:"Angeforderter Modus nach Wiederherstellung beobachtet",different_mode_observed_after_recovery:"Anderer Modus nach Wiederherstellung beobachtet"},it:{requested_mode_observed_after_recovery:"Modalità richiesta osservata dopo il ripristino",different_mode_observed_after_recovery:"Modalità diversa osservata dopo il ripristino"}};
const NETWORK_COPY = {
  en:{devices:"Devices & Functions",network:"Network overview",physical_devices:"Physical devices",logical_functions:"Logical functions",gateway:"Communication gateway",physical_owner:"Physical owner",show_inactive:"Show inactive",show_unresolved:"Show unresolved",network_active:"Active",network_inactive:"Inactive",network_unresolved:"Unresolved",technical_information:"Technical information",rename:"Rename",user_name:"User-defined name",serial_number:"Serial number",search_objects:"Search devices & functions",rename_confirmed:"Name saved",rename_failed:"Name could not be saved",owner_unknown:"Owner not confirmed",activation_not_confirmed:"Configured: activation not confirmed",operation_not_confirmed:"Operation not confirmed"},
  nl:{devices:"Apparaten & functies",network:"Netwerkoverzicht",physical_devices:"Fysieke apparaten",logical_functions:"Logische functies",gateway:"Communicatiegateway",physical_owner:"Fysieke eigenaar",show_inactive:"Toon inactieve",show_unresolved:"Toon onbevestigde",network_active:"Actief",network_inactive:"Inactief",network_unresolved:"Onbevestigd",technical_information:"Technische informatie",rename:"Hernoemen",user_name:"Gebruikersnaam",serial_number:"Serienummer",search_objects:"Zoek apparaten & functies",rename_confirmed:"Naam opgeslagen",rename_failed:"Naam kon niet worden opgeslagen",owner_unknown:"Eigenaar niet bevestigd",activation_not_confirmed:"Geconfigureerd: activering niet bevestigd",operation_not_confirmed:"Werking niet bevestigd"},
  fr:{devices:"Appareils et fonctions",network:"Vue du réseau",physical_devices:"Appareils physiques",logical_functions:"Fonctions logiques",gateway:"Passerelle de communication",physical_owner:"Contrôleur propriétaire",show_inactive:"Afficher les inactifs",show_unresolved:"Afficher les non confirmés",network_active:"Actif",network_inactive:"Inactif",network_unresolved:"Non confirmé",technical_information:"Informations techniques",rename:"Renommer",user_name:"Nom personnalisé",serial_number:"Numéro de série",search_objects:"Rechercher appareils et fonctions",rename_confirmed:"Nom enregistré",rename_failed:"Impossible d’enregistrer le nom",owner_unknown:"Propriétaire non confirmé",activation_not_confirmed:"Configuré : activation non confirmée",operation_not_confirmed:"Fonctionnement non confirmé"},
  de:{devices:"Geräte & Funktionen",network:"Netzwerkübersicht",physical_devices:"Physische Geräte",logical_functions:"Logische Funktionen",gateway:"Kommunikationsgateway",physical_owner:"Zugehöriger Regler",show_inactive:"Inaktive anzeigen",show_unresolved:"Unbestätigte anzeigen",network_active:"Aktiv",network_inactive:"Inaktiv",network_unresolved:"Unbestätigt",technical_information:"Technische Informationen",rename:"Umbenennen",user_name:"Benutzerdefinierter Name",serial_number:"Seriennummer",search_objects:"Geräte und Funktionen suchen",rename_confirmed:"Name gespeichert",rename_failed:"Name konnte nicht gespeichert werden",owner_unknown:"Zugehörigkeit nicht bestätigt",activation_not_confirmed:"Konfiguriert: Aktivierung nicht bestätigt",operation_not_confirmed:"Betrieb nicht bestätigt"},
  it:{devices:"Dispositivi e funzioni",network:"Panoramica di rete",physical_devices:"Dispositivi fisici",logical_functions:"Funzioni logiche",gateway:"Gateway di comunicazione",physical_owner:"Regolatore proprietario",show_inactive:"Mostra inattivi",show_unresolved:"Mostra non confermati",network_active:"Attivo",network_inactive:"Inattivo",network_unresolved:"Non confermato",technical_information:"Informazioni tecniche",rename:"Rinomina",user_name:"Nome personalizzato",serial_number:"Numero di serie",search_objects:"Cerca dispositivi e funzioni",rename_confirmed:"Nome salvato",rename_failed:"Impossibile salvare il nome",owner_unknown:"Proprietario non confermato",activation_not_confirmed:"Configurato: attivazione non confermata",operation_not_confirmed:"Funzionamento non confermato"}
};
const NATIVE_SLOT_COPY={en:{function_reference:"Function selection",native_slot:"slot",weekly_reference:"Weekly program",unassigned_reference:"Unassigned"},nl:{function_reference:"Functieselectie",native_slot:"slot",weekly_reference:"Weekprogramma",unassigned_reference:"Niet toegewezen"},fr:{function_reference:"Sélection de fonctions",native_slot:"emplacement",weekly_reference:"Programme hebdomadaire",unassigned_reference:"Non attribué"},de:{function_reference:"Funktionsauswahl",native_slot:"Platz",weekly_reference:"Wochenprogramm",unassigned_reference:"Nicht zugeordnet"},it:{function_reference:"Selezione funzioni",native_slot:"slot",weekly_reference:"Programma settimanale",unassigned_reference:"Non assegnato"}};
const NATIVE_FUNCTION_TYPES={
  en:{"heating_demand":"Heating demand","heating_pump":"Heating pump","heating_valve":"Heating valve","Frei":"Free slot","Parallelrelais":"Parallel relay","Mischer":"Mixer","Boilerladung":"Zone loading","Fehlerrelais":"Error relay","Waermeaustausch":"Heat exchange","Feststoffkessel":"Solid fuel boiler","ZirkulationDeprecated":"Circulation","Ruecklaufanhebung":"Return temperature boost","Funktionsblock":"Function block","Strahlungsschalter":"Irradiation switch","RLBeimischung":"Return mixing","Volumenstromueberwachung":"Flow monitoring","ThDesinfektion":"Thermal disinfection","ThBwErwaermung":"DHW heating","BwVorerwaermung":"DHW preheating","Zirkulation":"Circulation","Intern":"Heating circuit","Roehrenkollektor":"Tube collector","Bypass":"Bypass","CsBypass":"CS bypass","Zieltemperatur":"Target temperature","Frostschutz":"Frost protection","NhUnterdrueckung":"Supplementary heating suppression","Bereitschaft":"Standby","ExtWT":"External heat exchanger","Drainback":"Drainback","Zwillingspumpe":"Twin pump","Ueberwaerme":"Excess heat dissipation","Druckueberwachung":"Pressure monitoring","Wmz":"Heat meter","Impulszaehler":"Impulse counter"},
  nl:{"heating_demand":"Warmtevraag","heating_pump":"Verwarmingspomp","heating_valve":"Verwarmingsventiel","Frei":"Vrij slot","Parallelrelais":"Parallelrelais","Mischer":"Mengklep","Boilerladung":"Zonelading","Fehlerrelais":"Storingsrelais","Waermeaustausch":"Warmtewisseling","Feststoffkessel":"Vastebrandstofketel","ZirkulationDeprecated":"Circulatie","Ruecklaufanhebung":"Retourtemperatuurverhoging","Funktionsblock":"Functieblok","Strahlungsschalter":"Instralingsschakelaar","RLBeimischung":"Retourmenging","Volumenstromueberwachung":"Debietbewaking","ThDesinfektion":"Thermische desinfectie","ThBwErwaermung":"Warmwaterverwarming","BwVorerwaermung":"Warmwatervoorverwarming","Zirkulation":"Circulatie","Intern":"Verwarmingscircuit","Roehrenkollektor":"Buiscollector","Bypass":"Bypass","CsBypass":"CS-bypass","Zieltemperatur":"Doeltemperatuur","Frostschutz":"Vorstbeveiliging","NhUnterdrueckung":"Onderdrukking bijverwarming","Bereitschaft":"Stand-by","ExtWT":"Externe warmtewisselaar","Drainback":"Drainback","Zwillingspumpe":"Dubbele pomp","Ueberwaerme":"Overwarmteafvoer","Druckueberwachung":"Drukbewaking","Wmz":"Warmtemeter","Impulszaehler":"Pulsteller"},
  fr:{"heating_demand":"Demande de chaleur","heating_pump":"Pompe de chauffage","heating_valve":"Vanne de chauffage","Frei":"Emplacement libre","Parallelrelais":"Relais parallèle","Mischer":"Vanne mélangeuse","Boilerladung":"Charge de zone","Fehlerrelais":"Relais de défaut","Waermeaustausch":"Échange thermique","Feststoffkessel":"Chaudière à combustible solide","ZirkulationDeprecated":"Circulation","Ruecklaufanhebung":"Relèvement du retour","Funktionsblock":"Bloc de fonctions","Strahlungsschalter":"Interrupteur d'irradiation","RLBeimischung":"Mélange retour","Volumenstromueberwachung":"Surveillance du débit","ThDesinfektion":"Désinfection thermique","ThBwErwaermung":"Chauffage ECS","BwVorerwaermung":"Préchauffage ECS","Zirkulation":"Circulation","Intern":"Circuit de chauffage","Roehrenkollektor":"Capteur tubulaire","Bypass":"Bypass","CsBypass":"Bypass CS","Zieltemperatur":"Température cible","Frostschutz":"Protection antigel","NhUnterdrueckung":"Suppression appoint","Bereitschaft":"Veille","ExtWT":"Échangeur externe","Drainback":"Drainback","Zwillingspumpe":"Pompe double","Ueberwaerme":"Évacuation de chaleur excédentaire","Druckueberwachung":"Surveillance de pression","Wmz":"Compteur de chaleur","Impulszaehler":"Compteur d'impulsions"},
  de:{"heating_demand":"Wärmeanforderung","heating_pump":"Heizungspumpe","heating_valve":"Heizungsventil","Frei":"Freier Platz","Parallelrelais":"Parallelrelais","Mischer":"Mischer","Boilerladung":"Zonenladung","Fehlerrelais":"Fehlerrelais","Waermeaustausch":"Wärmeaustausch","Feststoffkessel":"Festbrennstoffkessel","ZirkulationDeprecated":"Zirkulation","Ruecklaufanhebung":"Rücklaufanhebung","Funktionsblock":"Funktionsblock","Strahlungsschalter":"Einstrahlungsschalter","RLBeimischung":"Rücklaufbeimischung","Volumenstromueberwachung":"Volumenstromüberwachung","ThDesinfektion":"Thermische Desinfektion","ThBwErwaermung":"Brauchwassererwärmung","BwVorerwaermung":"Brauchwasservorerwärmung","Zirkulation":"Zirkulation","Intern":"Heizkreis","Roehrenkollektor":"Röhrenkollektor","Bypass":"Bypass","CsBypass":"CS-Bypass","Zieltemperatur":"Zieltemperatur","Frostschutz":"Frostschutz","NhUnterdrueckung":"Nachheizungsunterdrückung","Bereitschaft":"Bereitschaft","ExtWT":"Externer Wärmetauscher","Drainback":"Drainback","Zwillingspumpe":"Zwillingspumpe","Ueberwaerme":"Überwärmeabfuhr","Druckueberwachung":"Drucküberwachung","Wmz":"Wärmemengenzähler","Impulszaehler":"Impulszähler"},
  it:{"heating_demand":"Richiesta di calore","heating_pump":"Pompa di riscaldamento","heating_valve":"Valvola di riscaldamento","Frei":"Slot libero","Parallelrelais":"Relè parallelo","Mischer":"Miscelatore","Boilerladung":"Caricamento zona","Fehlerrelais":"Relè di errore","Waermeaustausch":"Scambio termico","Feststoffkessel":"Caldaia a combustibile solido","ZirkulationDeprecated":"Circolazione","Ruecklaufanhebung":"Innalzamento del ritorno","Funktionsblock":"Blocco funzione","Strahlungsschalter":"Interruttore di irraggiamento","RLBeimischung":"Miscelazione ritorno","Volumenstromueberwachung":"Monitoraggio portata","ThDesinfektion":"Disinfezione termica","ThBwErwaermung":"Riscaldamento ACS","BwVorerwaermung":"Preriscaldamento ACS","Zirkulation":"Circolazione","Intern":"Circuito di riscaldamento","Roehrenkollektor":"Collettore a tubi","Bypass":"Bypass","CsBypass":"Bypass CS","Zieltemperatur":"Temperatura obiettivo","Frostschutz":"Protezione antigelo","NhUnterdrueckung":"Soppressione integrazione","Bereitschaft":"Standby","ExtWT":"Scambiatore esterno","Drainback":"Drainback","Zwillingspumpe":"Pompa gemella","Ueberwaerme":"Dissipazione calore in eccesso","Druckueberwachung":"Monitoraggio pressione","Wmz":"Contatore di calore","Impulszaehler":"Contatore impulsi"}
};
const CONNECTION_COPY={en:{report_load:"Load parameter catalogue",dashboard_unavailable:"Dashboard connection unavailable. Refresh to reconnect.",dashboard_reconnecting:"Reconnecting to Home Assistant",report_loading:"Loading parameter inventory"},nl:{report_load:"Parametercatalogus laden",dashboard_unavailable:"Dashboardverbinding niet beschikbaar. Vernieuw om opnieuw te verbinden.",dashboard_reconnecting:"Opnieuw verbinden met Home Assistant",report_loading:"Parameterinventaris laden"},fr:{report_load:"Charger le catalogue de paramètres",dashboard_unavailable:"Connexion au tableau de bord indisponible. Actualisez pour vous reconnecter.",dashboard_reconnecting:"Reconnexion à Home Assistant",report_loading:"Chargement de l’inventaire des paramètres"},de:{report_load:"Parameterkatalog laden",dashboard_unavailable:"Dashboard-Verbindung nicht verfügbar. Zum erneuten Verbinden aktualisieren.",dashboard_reconnecting:"Erneute Verbindung zu Home Assistant",report_loading:"Parameterinventar wird geladen"},it:{report_load:"Carica il catalogo dei parametri",dashboard_unavailable:"Connessione alla dashboard non disponibile. Aggiornare per riconnettersi.",dashboard_reconnecting:"Riconnessione a Home Assistant",report_loading:"Caricamento inventario parametri"}};
const PAGE_COPY={
  en:{integration_options:"Integration options",communication_options:"Communication options",dashboard_option:"Dashboard",engineering_option:"Engineering access",performance_option:"Periodic VBus performance test",keep_connected_option:"Keep connection open",command_only_option:"VBus command-only test",automatic_option:"Automatic",gateway_telemetry:"Gateway telemetry",parameter_communication:"Parameter communication",dashboard_connection:"Dashboard connection",native_function_inventory:"Native function inventory",native_type:"Native type",native_instance:"Instance",native_activity:"Configured activity",gateway_connection:"Gateway connection",gateway_type:"Gateway type",gateway_host:"Host",gateway_port:"Port",http_credentials:"HTTP credentials configured",vbus_credentials:"VBus credentials configured",hardware_inventory:"Hardware inventory",functional_inventory:"Functional inventory",mapping_inventory:"Input & output mapping",configuration_capture:"Configuration capture & comparison",connection_health:"Connection health",recovery_health:"Errors & recovery",advanced_protocol:"Protocol testing",function_name:"Object name",no_mapping_evidence:"No confirmed assignment evidence",discovery_heading:"Discovery",application_preferences:"Application preferences",communication_preferences:"Communication preferences",gateway_identity:"Gateway identity",mapping_status:"Resolution",not_applicable:"Not applicable",parameter_catalogue:"Native parameter catalogue",slot_free:"Free slot",activity_disabled:"Disabled",activity_enabled:"Enabled",activity_switch_controlled:"External switch",mapping_ambiguous:"Ambiguous",mapping_linked:"Verified link",family_arrangement:"Arrangement functions",family_heating_shared:"Shared heating",family_heating_optional:"Heating functions",family_heating_circuit:"Heating circuits",family_heat_meter:"Heat quantity meters",family_solar:"Solar functions",family_other:"Other native functions and programs",family_weekly:"Weekly programs",performance_calibration:"Performance & calibration",stored_reference:"Stored reference; applicability not confirmed",actor_reference:"Native actor ID",output_reference:"Encoded output reference",program_initialized:"Allocated · initialized",program_not_initialized:"Allocated · not initialized"},
  nl:{integration_options:"Integratie-opties",communication_options:"Communicatie-opties",dashboard_option:"Dashboard",engineering_option:"Engineeringtoegang",performance_option:"Periodieke VBus-performancetest",keep_connected_option:"Verbinding openhouden",command_only_option:"VBus-test: alleen commando’s",automatic_option:"Automatisch",gateway_telemetry:"Gatewaytelemetrie",parameter_communication:"Parametercommunicatie",dashboard_connection:"Dashboardverbinding",native_function_inventory:"Native functie-inventaris",native_type:"Native type",native_instance:"Instantie",native_activity:"Ingestelde activiteit",gateway_connection:"Gatewayverbinding",gateway_type:"Gatewaytype",gateway_host:"Host",gateway_port:"Poort",http_credentials:"HTTP-inloggegevens ingesteld",vbus_credentials:"VBus-inloggegevens ingesteld",hardware_inventory:"Hardware-inventaris",functional_inventory:"Functie-inventaris",mapping_inventory:"Ingangs- en uitgangstoewijzing",configuration_capture:"Configuratieopname en vergelijking",connection_health:"Verbindingsstatus",recovery_health:"Fouten en herstel",advanced_protocol:"Protocoltests",function_name:"Objectnaam",no_mapping_evidence:"Geen bevestigde toewijzingen",discovery_heading:"Detectie",application_preferences:"Applicatievoorkeuren",communication_preferences:"Communicatievoorkeuren",gateway_identity:"Gateway-identiteit",mapping_status:"Resolutie",not_applicable:"Niet van toepassing",parameter_catalogue:"Native parametercatalogus",slot_free:"Vrije positie",activity_disabled:"Uitgeschakeld",activity_enabled:"Ingeschakeld",activity_switch_controlled:"Externe schakelaar",mapping_ambiguous:"Dubbelzinnig",mapping_linked:"Bevestigde koppeling",family_arrangement:"Installatiefuncties",family_heating_shared:"Gedeelde verwarming",family_heating_optional:"Verwarmingsfuncties",family_heating_circuit:"Verwarmingskringen",family_heat_meter:"Warmtemeters",family_solar:"Zonnefuncties",family_other:"Andere native functies en programma’s",family_weekly:"Weekprogramma’s",performance_calibration:"Performance en kalibratie",stored_reference:"Opgeslagen referentie; toepasbaarheid niet bevestigd",actor_reference:"Native actor-ID",output_reference:"Gecodeerde uitgangsreferentie",program_initialized:"Toegewezen · geïnitialiseerd",program_not_initialized:"Toegewezen · niet geïnitialiseerd"},
  fr:{integration_options:"Options d’intégration",communication_options:"Options de communication",dashboard_option:"Tableau de bord",engineering_option:"Accès ingénierie",performance_option:"Test périodique de performance VBus",keep_connected_option:"Maintenir la connexion",command_only_option:"Test VBus : commandes uniquement",automatic_option:"Automatique",gateway_telemetry:"Télémétrie de la passerelle",parameter_communication:"Communication des paramètres",dashboard_connection:"Connexion au tableau de bord",native_function_inventory:"Inventaire des fonctions natives",native_type:"Type natif",native_instance:"Instance",native_activity:"Activité configurée",gateway_connection:"Connexion à la passerelle",gateway_type:"Type de passerelle",gateway_host:"Hôte",gateway_port:"Port",http_credentials:"Identifiants HTTP configurés",vbus_credentials:"Identifiants VBus configurés",hardware_inventory:"Inventaire matériel",functional_inventory:"Inventaire fonctionnel",mapping_inventory:"Affectation des entrées et sorties",configuration_capture:"Capture et comparaison de configuration",connection_health:"État des connexions",recovery_health:"Erreurs et récupération",advanced_protocol:"Tests de protocole",function_name:"Nom de l’objet",no_mapping_evidence:"Aucune affectation confirmée",discovery_heading:"Découverte",application_preferences:"Préférences de l’application",communication_preferences:"Préférences de communication",gateway_identity:"Identité de la passerelle",mapping_status:"Résolution",not_applicable:"Non applicable",parameter_catalogue:"Catalogue des paramètres natifs",slot_free:"Emplacement libre",activity_disabled:"Désactivé",activity_enabled:"Activé",activity_switch_controlled:"Interrupteur externe",mapping_ambiguous:"Ambigu",mapping_linked:"Lien confirmé",family_arrangement:"Fonctions de l’installation",family_heating_shared:"Chauffage partagé",family_heating_optional:"Fonctions de chauffage",family_heating_circuit:"Circuits de chauffage",family_heat_meter:"Compteurs de chaleur",family_solar:"Fonctions solaires",family_other:"Autres fonctions et programmes natifs",family_weekly:"Programmes hebdomadaires",performance_calibration:"Performance et étalonnage",stored_reference:"Référence enregistrée ; applicabilité non confirmée",actor_reference:"ID d’actionneur natif",output_reference:"Référence de sortie codée",program_initialized:"Alloué · initialisé",program_not_initialized:"Alloué · non initialisé"},
  de:{integration_options:"Integrationsoptionen",communication_options:"Kommunikationsoptionen",dashboard_option:"Dashboard",engineering_option:"Engineering-Zugriff",performance_option:"Regelmäßiger VBus-Leistungstest",keep_connected_option:"Verbindung offen halten",command_only_option:"VBus-Test: nur Befehle",automatic_option:"Automatisch",gateway_telemetry:"Gateway-Telemetrie",parameter_communication:"Parameterkommunikation",dashboard_connection:"Dashboard-Verbindung",native_function_inventory:"Natives Funktionsinventar",native_type:"Nativer Typ",native_instance:"Instanz",native_activity:"Konfigurierte Aktivität",gateway_connection:"Gateway-Verbindung",gateway_type:"Gateway-Typ",gateway_host:"Host",gateway_port:"Port",http_credentials:"HTTP-Zugangsdaten konfiguriert",vbus_credentials:"VBus-Zugangsdaten konfiguriert",hardware_inventory:"Hardware-Inventar",functional_inventory:"Funktionsinventar",mapping_inventory:"Ein- und Ausgangszuordnung",configuration_capture:"Konfigurationserfassung und Vergleich",connection_health:"Verbindungsstatus",recovery_health:"Fehler und Wiederherstellung",advanced_protocol:"Protokolltests",function_name:"Objektname",no_mapping_evidence:"Keine bestätigten Zuordnungen",discovery_heading:"Erkennung",application_preferences:"Anwendungseinstellungen",communication_preferences:"Kommunikationseinstellungen",gateway_identity:"Gateway-Identität",mapping_status:"Auflösung",not_applicable:"Nicht anwendbar",parameter_catalogue:"Nativer Parameterkatalog",slot_free:"Freier Platz",activity_disabled:"Deaktiviert",activity_enabled:"Aktiviert",activity_switch_controlled:"Externer Schalter",mapping_ambiguous:"Mehrdeutig",mapping_linked:"Bestätigte Zuordnung",family_arrangement:"Anlagenfunktionen",family_heating_shared:"Gemeinsame Heizung",family_heating_optional:"Heizungsfunktionen",family_heating_circuit:"Heizkreise",family_heat_meter:"Wärmemengenzähler",family_solar:"Solarfunktionen",family_other:"Weitere native Funktionen und Programme",family_weekly:"Wochenprogramme",performance_calibration:"Leistung und Kalibrierung",stored_reference:"Gespeicherte Referenz; Anwendbarkeit nicht bestätigt",actor_reference:"Native Aktor-ID",output_reference:"Codierte Ausgangsreferenz",program_initialized:"Belegt · initialisiert",program_not_initialized:"Belegt · nicht initialisiert"},
  it:{integration_options:"Opzioni di integrazione",communication_options:"Opzioni di comunicazione",dashboard_option:"Dashboard",engineering_option:"Accesso ingegneria",performance_option:"Test periodico delle prestazioni VBus",keep_connected_option:"Mantenere la connessione",command_only_option:"Test VBus: solo comandi",automatic_option:"Automatico",gateway_telemetry:"Telemetria del gateway",parameter_communication:"Comunicazione parametri",dashboard_connection:"Connessione dashboard",native_function_inventory:"Inventario funzioni native",native_type:"Tipo nativo",native_instance:"Istanza",native_activity:"Attività configurata",gateway_connection:"Connessione gateway",gateway_type:"Tipo di gateway",gateway_host:"Host",gateway_port:"Porta",http_credentials:"Credenziali HTTP configurate",vbus_credentials:"Credenziali VBus configurate",hardware_inventory:"Inventario hardware",functional_inventory:"Inventario funzionale",mapping_inventory:"Assegnazione ingressi e uscite",configuration_capture:"Acquisizione e confronto configurazione",connection_health:"Stato connessioni",recovery_health:"Errori e ripristino",advanced_protocol:"Test di protocollo",function_name:"Nome oggetto",no_mapping_evidence:"Nessuna assegnazione confermata",discovery_heading:"Rilevamento",application_preferences:"Preferenze applicazione",communication_preferences:"Preferenze comunicazione",gateway_identity:"Identità gateway",mapping_status:"Risoluzione",not_applicable:"Non applicabile",parameter_catalogue:"Catalogo parametri nativi",slot_free:"Slot libero",activity_disabled:"Disattivato",activity_enabled:"Attivato",activity_switch_controlled:"Interruttore esterno",mapping_ambiguous:"Ambiguo",mapping_linked:"Collegamento verificato",family_arrangement:"Funzioni impianto",family_heating_shared:"Riscaldamento condiviso",family_heating_optional:"Funzioni riscaldamento",family_heating_circuit:"Circuiti di riscaldamento",family_heat_meter:"Contatori di calore",family_solar:"Funzioni solari",family_other:"Altre funzioni e programmi nativi",family_weekly:"Programmi settimanali",performance_calibration:"Prestazioni e calibrazione",stored_reference:"Riferimento memorizzato; applicabilità non confermata",actor_reference:"ID attuatore nativo",output_reference:"Riferimento uscita codificato",program_initialized:"Allocato · inizializzato",program_not_initialized:"Allocato · non inizializzato"}
};
const CLEANUP_COPY={"en":{"registry_cleanup":"Registry maintenance","cleanup_notice":"Review technical command fields and direct automation, script, scene and group references. Hide changes visibility only. Disable stops the native entity; check any dynamic or external consumers before selection.","cleanup_hide":"Hide selected","cleanup_restore":"Restore selected","cleanup_transport_only":"Technical module command","cleanup_protected":"Protected user name or alias","cleanup_existing_choice":"Existing registry choice","cleanup_cleanup_hidden":"Hidden by this cleanup","cleanup_ambiguous":"Ambiguous source","cleanup_review":"Preview registry","cleanup_disable":"Disable selected","cleanup_enable":"Re-enable selected","cleanup_cleanup_disabled":"Disabled by this cleanup","cleanup_references":"Known references","cleanup_select_all":"Select all eligible","cleanup_deselect_all":"Deselect all","reset_preview":"Preview reset & rebuild","reset_apply":"Reset & rebuild","reset_confirm":"Remove reviewed obsolete registrations and reload this integration? Referenced, customized and ambiguous entries are retained. External references may not be detectable. A registry review export is not a full HA backup; use a HA backup for rollback.","reset_export":"Download registry review","reset_protected":"Retained / protected","rpt_read_only":"Read-only RPT settings","rpt_applicability":"Stored value; applicability not confirmed","reset_removed":"Removed registrations","reset_reload_ok":"Reload succeeded","reset_reload_failed":"Reload not confirmed","configured_status":"Configured","configured_enabled":"Configured: enabled","configured_switch_controlled":"Configured: external switch","configured_disabled":"Configured: disabled","canonical_alias":"Redundant native alias","unused_native_function":"Released native function","reset_to_remove":"To remove","reset_devices":"Devices to remove","reset_protected_devices":"Protected devices","rpt_applicability_applicable":"Applicable","rpt_applicability_inactive":"Inactive condition","rpt_applicability_not_confirmed":"Applicability not confirmed","rpt_other_settings":"Unverified or technical settings","raw_only":"Raw value only","value_conflict":"Conflicting values","reset_readback_observed":"Registry identities verified after reload","reset_inventory_current":"Native inventory reconciled","reset_inventory_discovery_pending":"Native discovery is still pending","reset_inventory_controller_unverified":"Current controller is unverified","reset_inventory_catalogue_unverified":"Exact catalogue is unverified","reset_inventory_ownership_pending":"Native ownership is unresolved","reset_unresolved_owners":"Unresolved native owners","reset_readback_incomplete":"Registry readback incomplete","reset_retained_changed":"Retained identities changed or missing","reset_removed_reappeared":"Removed identities reappeared","reset_references_changed":"Known direct references changed","reset_references_unverified":"Direct reference checks incomplete","reset_expected_native":"Missing native registrations to rebuild","reset_rebuilt_native":"Native registrations rebuilt","reset_pending_native":"Native rebuild pending","reset_status":"Recheck rebuild result","reset_no_result":"No registry rebuild result in the current session","not_configured":"Not configured","declared_ports":"Profile-declared ports","outside_profile_ports":"Reported outside profile","current_io_properties":"Current I/O properties","cached_io_properties":"Cached I/O properties","configured_slots":"Configured function slots","activity_confirmed":"Activation confirmed","fully_understood":"Fully understood functions","reference_admitted_reference":"Admitted native references","reference_inapplicable":"Inapplicable references","reference_technical":"Technical references","reference_unassigned":"Unassigned references","reference_unresolved":"Unresolved references","identity_confirmed":"Identity confirmed","scope_confirmed":"Property scope confirmed","Expected references":"Expected references","registry_without_physical_mapping":"Registry without physical mapping","timestamp_unconfirmed":"Timestamp not confirmed"},"nl":{"registry_cleanup":"Registryonderhoud","cleanup_notice":"Controleer technische command fields en directe verwijzingen in automatiseringen, scripts, scènes en groepen. Verbergen wijzigt alleen zichtbaarheid. Uitschakelen stopt de native entiteit; controleer dynamische en externe gebruikers vóór selectie.","cleanup_hide":"Selectie verbergen","cleanup_restore":"Selectie herstellen","cleanup_transport_only":"Technisch modulecommando","cleanup_protected":"Beschermde gebruikersnaam of alias","cleanup_existing_choice":"Bestaande registerkeuze","cleanup_cleanup_hidden":"Verborgen door deze opschoning","cleanup_ambiguous":"Dubbelzinnige bron","cleanup_review":"Register controleren","cleanup_disable":"Selectie uitschakelen","cleanup_enable":"Selectie inschakelen","cleanup_cleanup_disabled":"Uitgeschakeld door deze opschoning","cleanup_references":"Bekende verwijzingen","cleanup_select_all":"Selecteer alle geschikte entiteiten","cleanup_deselect_all":"Deselecteer alles","reset_preview":"Reset & rebuild bekijken","reset_apply":"Reset & rebuild","reset_confirm":"De beoordeelde verouderde registraties verwijderen en deze integratie herladen? Gebruikte, aangepaste en ambigue entries blijven behouden. Externe referenties zijn mogelijk niet detecteerbaar. De export is geen volledige HA-back-up; gebruik daarvoor een HA-back-up.","reset_export":"Registryreview downloaden","reset_protected":"Behouden / beschermd","rpt_read_only":"Read-only RPT-instellingen","rpt_applicability":"Opgeslagen waarde; toepasselijkheid niet bevestigd","reset_removed":"Verwijderde registraties","reset_reload_ok":"Herladen gelukt","reset_reload_failed":"Herladen niet bevestigd","configured_status":"Geconfigureerd","configured_enabled":"Geconfigureerd: aan","configured_switch_controlled":"Geconfigureerd: externe schakelaar","configured_disabled":"Geconfigureerd: uit","canonical_alias":"Overbodige native alias","unused_native_function":"Vrijgegeven native functie","reset_to_remove":"Te verwijderen","reset_devices":"Te verwijderen devices","reset_protected_devices":"Beschermde devices","rpt_applicability_applicable":"Toepasselijk","rpt_applicability_inactive":"Voorwaarde niet actief","rpt_applicability_not_confirmed":"Toepasselijkheid niet bevestigd","rpt_other_settings":"Onbevestigde of technische instellingen","raw_only":"Alleen ruwe waarde","value_conflict":"Tegenstrijdige waarden","reset_readback_observed":"Registry-identiteiten gecontroleerd na herladen","reset_inventory_current":"Native inventaris gereconcilieerd","reset_inventory_discovery_pending":"Native Discovery loopt nog","reset_inventory_controller_unverified":"Actuele controller niet bevestigd","reset_inventory_catalogue_unverified":"Exacte catalogus niet bevestigd","reset_inventory_ownership_pending":"Native eigenaarschap niet bevestigd","reset_unresolved_owners":"Onopgeloste native eigenaars","reset_readback_incomplete":"Registry-readback onvolledig","reset_retained_changed":"Behouden identiteiten gewijzigd of ontbrekend","reset_removed_reappeared":"Verwijderde identiteiten opnieuw verschenen","reset_references_changed":"Bekende directe referenties gewijzigd","reset_references_unverified":"Controle directe referenties onvolledig","reset_expected_native":"Ontbrekende native registraties te herstellen","reset_rebuilt_native":"Native registraties hersteld","reset_pending_native":"Native herstel nog niet bevestigd","reset_status":"Hercontrole resultaat","reset_no_result":"Geen registry-herstelresultaat in de huidige sessie","not_configured":"Niet geconfigureerd","declared_ports":"Poorten volgens profiel","outside_profile_ports":"Gemeld buiten profiel","current_io_properties":"Actuele I/O-eigenschappen","cached_io_properties":"Bewaarde I/O-eigenschappen","configured_slots":"Geconfigureerde functieslots","activity_confirmed":"Activering bevestigd","fully_understood":"Volledig begrepen functies","reference_admitted_reference":"Bevestigde native referenties","reference_inapplicable":"Niet-toepasselijke referenties","reference_technical":"Technische referenties","reference_unassigned":"Niet-toegewezen referenties","reference_unresolved":"Onopgeloste referenties","identity_confirmed":"Identiteit bevestigd","scope_confirmed":"Eigenschappenscope bevestigd","Expected references":"Verwachte referenties","registry_without_physical_mapping":"Register zonder fysieke koppeling","timestamp_unconfirmed":"Tijdstip niet bevestigd"},"fr":{"registry_cleanup":"Maintenance du registre","cleanup_notice":"Vérifiez les commandes techniques et références directes des automatisations, scripts, scènes et groupes. Masquer change la visibilité seule. Désactiver arrête l’entité ; vérifiez les consommateurs externes et dynamiques avant sélection.","cleanup_hide":"Masquer la sélection","cleanup_restore":"Restaurer la sélection","cleanup_transport_only":"Commande technique de module","cleanup_protected":"Nom ou alias protégé","cleanup_existing_choice":"Choix existant du registre","cleanup_cleanup_hidden":"Masqué par ce nettoyage","cleanup_ambiguous":"Source ambiguë","cleanup_review":"Vérifier le registre","cleanup_disable":"Désactiver la sélection","cleanup_enable":"Réactiver la sélection","cleanup_cleanup_disabled":"Désactivé par ce nettoyage","cleanup_references":"Références connues","cleanup_select_all":"Tout sélectionner (éligible)","cleanup_deselect_all":"Tout désélectionner","reset_preview":"Examiner la réinitialisation","reset_apply":"Réinitialiser et reconstruire","reset_confirm":"Supprimer les inscriptions obsolètes examinées et recharger cette intégration ? Les entrées référencées, personnalisées et ambiguës sont conservées. Les références externes peuvent être indétectables. Cet export ne remplace pas une sauvegarde HA.","reset_export":"Télécharger le registre examiné","reset_protected":"Conservées / protégées","rpt_read_only":"Paramètres RPT en lecture seule","rpt_applicability":"Valeur enregistrée ; applicabilité non confirmée","reset_removed":"Inscriptions supprimées","reset_reload_ok":"Rechargement réussi","reset_reload_failed":"Rechargement non confirmé","configured_status":"Configuré","configured_enabled":"Configuré : activé","configured_switch_controlled":"Configuré : interrupteur externe","configured_disabled":"Configuré : désactivé","canonical_alias":"Alias natif redondant","unused_native_function":"Fonction native libérée","reset_to_remove":"À supprimer","reset_devices":"Appareils à supprimer","reset_protected_devices":"Appareils protégés","rpt_applicability_applicable":"Applicable","rpt_applicability_inactive":"Condition inactive","rpt_applicability_not_confirmed":"Applicabilité non confirmée","rpt_other_settings":"Paramètres non confirmés ou techniques","raw_only":"Valeur brute uniquement","value_conflict":"Valeurs contradictoires","reset_readback_observed":"Identités du registre vérifiées après rechargement","reset_inventory_current":"Inventaire natif réconcilié","reset_inventory_discovery_pending":"Découverte native en cours","reset_inventory_controller_unverified":"Contrôleur actuel non vérifié","reset_inventory_catalogue_unverified":"Catalogue exact non vérifié","reset_inventory_ownership_pending":"Propriété native non résolue","reset_unresolved_owners":"Propriétaires natifs non résolus","reset_readback_incomplete":"Vérification du registre incomplète","reset_retained_changed":"Identités conservées modifiées ou manquantes","reset_removed_reappeared":"Identités supprimées réapparues","reset_references_changed":"Références directes connues modifiées","reset_references_unverified":"Vérification des références directes incomplète","reset_expected_native":"Enregistrements natifs manquants à reconstruire","reset_rebuilt_native":"Enregistrements natifs reconstruits","reset_pending_native":"Reconstruction native en attente","reset_status":"Vérifier la reconstruction","reset_no_result":"Aucun résultat de reconstruction dans la session actuelle","not_configured":"Non configuré","declared_ports":"Ports déclarés par le profil","outside_profile_ports":"Signalés hors profil","current_io_properties":"Propriétés E/S actuelles","cached_io_properties":"Propriétés E/S en cache","configured_slots":"Emplacements de fonction configurés","activity_confirmed":"Activation confirmée","fully_understood":"Fonctions entièrement comprises","reference_admitted_reference":"Références natives admises","reference_inapplicable":"Références non applicables","reference_technical":"Références techniques","reference_unassigned":"Références non attribuées","reference_unresolved":"Références non résolues","identity_confirmed":"Identité confirmée","scope_confirmed":"Périmètre des propriétés confirmé","Expected references":"Références attendues","registry_without_physical_mapping":"Registre sans liaison physique","timestamp_unconfirmed":"Horodatage non confirmé"},"de":{"registry_cleanup":"Registry-Wartung","cleanup_notice":"Technische Befehlsfelder und direkte Referenzen von Automationen, Skripten, Szenen und Gruppen prüfen. Ausblenden ändert nur die Sichtbarkeit. Deaktivieren stoppt die Entität; dynamische und externe Verbraucher vor Auswahl prüfen.","cleanup_hide":"Auswahl ausblenden","cleanup_restore":"Auswahl wiederherstellen","cleanup_transport_only":"Technischer Modulbefehl","cleanup_protected":"Geschützter Name oder Alias","cleanup_existing_choice":"Bestehende Registerauswahl","cleanup_cleanup_hidden":"Durch diese Bereinigung ausgeblendet","cleanup_ambiguous":"Mehrdeutige Quelle","cleanup_review":"Register prüfen","cleanup_disable":"Auswahl deaktivieren","cleanup_enable":"Auswahl aktivieren","cleanup_cleanup_disabled":"Durch diese Bereinigung deaktiviert","cleanup_references":"Bekannte Referenzen","cleanup_select_all":"Alle zulässigen auswählen","cleanup_deselect_all":"Auswahl aufheben","reset_preview":"Reset und Neuaufbau prüfen","reset_apply":"Reset und Neuaufbau","reset_confirm":"Geprüfte veraltete Einträge entfernen und diese Integration neu laden? Referenzierte, angepasste und mehrdeutige Einträge bleiben erhalten. Externe Referenzen sind eventuell nicht erkennbar. Der Export ersetzt kein HA-Backup.","reset_export":"Registry-Prüfung herunterladen","reset_protected":"Behalten / geschützt","rpt_read_only":"Schreibgeschützte RPT-Einstellungen","rpt_applicability":"Gespeicherter Wert; Anwendbarkeit nicht bestätigt","reset_removed":"Entfernte Einträge","reset_reload_ok":"Neu geladen","reset_reload_failed":"Neu laden nicht bestätigt","configured_status":"Konfiguriert","configured_enabled":"Konfiguriert: aktiviert","configured_switch_controlled":"Konfiguriert: externer Schalter","configured_disabled":"Konfiguriert: deaktiviert","canonical_alias":"Redundanter nativer Alias","unused_native_function":"Freigegebene native Funktion","reset_to_remove":"Zu entfernen","reset_devices":"Zu entfernende Geräte","reset_protected_devices":"Geschützte Geräte","rpt_applicability_applicable":"Anwendbar","rpt_applicability_inactive":"Inaktive Bedingung","rpt_applicability_not_confirmed":"Anwendbarkeit nicht bestätigt","rpt_other_settings":"Unbestätigte oder technische Einstellungen","raw_only":"Nur Rohwert","value_conflict":"Widersprüchliche Werte","reset_readback_observed":"Registry-Identitäten nach Neuladen geprüft","reset_inventory_current":"Natives Inventar abgeglichen","reset_inventory_discovery_pending":"Native Erkennung läuft noch","reset_inventory_controller_unverified":"Aktueller Regler nicht bestätigt","reset_inventory_catalogue_unverified":"Exakter Katalog nicht bestätigt","reset_inventory_ownership_pending":"Native Zuordnung ungeklärt","reset_unresolved_owners":"Ungeklärte native Zuordnungen","reset_readback_incomplete":"Registry-Prüfung unvollständig","reset_retained_changed":"Beibehaltene Identitäten geändert oder fehlend","reset_removed_reappeared":"Entfernte Identitäten erneut vorhanden","reset_references_changed":"Bekannte direkte Referenzen geändert","reset_references_unverified":"Prüfung direkter Referenzen unvollständig","reset_expected_native":"Fehlende native Registrierungen wiederherstellen","reset_rebuilt_native":"Native Registrierungen wiederhergestellt","reset_pending_native":"Native Wiederherstellung ausstehend","reset_status":"Wiederaufbau erneut prüfen","reset_no_result":"Kein Wiederaufbauergebnis in der aktuellen Sitzung","not_configured":"Nicht konfiguriert","declared_ports":"Profildeklarierte Anschlüsse","outside_profile_ports":"Außerhalb des Profils gemeldet","current_io_properties":"Aktuelle E/A-Eigenschaften","cached_io_properties":"Gespeicherte E/A-Eigenschaften","configured_slots":"Konfigurierte Funktionsplätze","activity_confirmed":"Aktivierung bestätigt","fully_understood":"Vollständig verstandene Funktionen","reference_admitted_reference":"Bestätigte native Referenzen","reference_inapplicable":"Nicht anwendbare Referenzen","reference_technical":"Technische Referenzen","reference_unassigned":"Nicht zugeordnete Referenzen","reference_unresolved":"Ungeklärte Referenzen","identity_confirmed":"Identität bestätigt","scope_confirmed":"Eigenschaftsumfang bestätigt","Expected references":"Erwartete Referenzen","registry_without_physical_mapping":"Register ohne physische Zuordnung","timestamp_unconfirmed":"Zeitstempel unbestätigt"},"it":{"registry_cleanup":"Manutenzione registro","cleanup_notice":"Verificare comandi tecnici e riferimenti diretti di automazioni, script, scene e gruppi. Nascondere cambia solo la visibilità. Disabilitare arresta l’entità; verificare i consumatori dinamici ed esterni prima della selezione.","cleanup_hide":"Nascondi selezione","cleanup_restore":"Ripristina selezione","cleanup_transport_only":"Comando tecnico modulo","cleanup_protected":"Nome o alias protetto","cleanup_existing_choice":"Scelta esistente del registro","cleanup_cleanup_hidden":"Nascosto da questa pulizia","cleanup_ambiguous":"Fonte ambigua","cleanup_review":"Verifica registro","cleanup_disable":"Disabilita selezione","cleanup_enable":"Riabilita selezione","cleanup_cleanup_disabled":"Disabilitato da questa pulizia","cleanup_references":"Riferimenti noti","cleanup_select_all":"Seleziona tutti gli idonei","cleanup_deselect_all":"Deseleziona tutto","reset_preview":"Esamina ripristino e ricostruzione","reset_apply":"Ripristina e ricostruisci","reset_confirm":"Rimuovere le registrazioni obsolete esaminate e ricaricare questa integrazione? Le voci referenziate, personalizzate e ambigue restano. I riferimenti esterni potrebbero non essere rilevabili. L'esportazione non sostituisce un backup HA.","reset_export":"Scarica revisione registro","reset_protected":"Conservate / protette","rpt_read_only":"Impostazioni RPT di sola lettura","rpt_applicability":"Valore memorizzato; applicabilità non confermata","reset_removed":"Registrazioni rimosse","reset_reload_ok":"Ricarica riuscita","reset_reload_failed":"Ricarica non confermata","configured_status":"Configurato","configured_enabled":"Configurato: abilitato","configured_switch_controlled":"Configurato: interruttore esterno","configured_disabled":"Configurato: disabilitato","canonical_alias":"Alias nativo ridondante","unused_native_function":"Funzione nativa rilasciata","reset_to_remove":"Da rimuovere","reset_devices":"Dispositivi da rimuovere","reset_protected_devices":"Dispositivi protetti","rpt_applicability_applicable":"Applicabile","rpt_applicability_inactive":"Condizione inattiva","rpt_applicability_not_confirmed":"Applicabilità non confermata","rpt_other_settings":"Impostazioni non confermate o tecniche","raw_only":"Solo valore grezzo","value_conflict":"Valori in conflitto","reset_readback_observed":"Identità del registro verificate dopo la ricarica","reset_inventory_current":"Inventario nativo riconciliato","reset_inventory_discovery_pending":"Rilevamento nativo ancora in corso","reset_inventory_controller_unverified":"Regolatore attuale non verificato","reset_inventory_catalogue_unverified":"Catalogo esatto non verificato","reset_inventory_ownership_pending":"Proprietà nativa non risolta","reset_unresolved_owners":"Proprietari nativi non risolti","reset_readback_incomplete":"Verifica del registro incompleta","reset_retained_changed":"Identità conservate modificate o mancanti","reset_removed_reappeared":"Identità rimosse ricomparse","reset_references_changed":"Riferimenti diretti noti modificati","reset_references_unverified":"Verifica dei riferimenti diretti incompleta","reset_expected_native":"Registrazioni native mancanti da ricostruire","reset_rebuilt_native":"Registrazioni native ricostruite","reset_pending_native":"Ricostruzione nativa in attesa","reset_status":"Recheck rebuild result","reset_no_result":"No registry rebuild result in the current session","not_configured":"Non configurato","declared_ports":"Porte dichiarate dal profilo","outside_profile_ports":"Segnalate fuori profilo","current_io_properties":"Proprietà I/O correnti","cached_io_properties":"Proprietà I/O in cache","configured_slots":"Slot funzione configurati","activity_confirmed":"Attivazione confermata","fully_understood":"Funzioni completamente comprese","reference_admitted_reference":"Riferimenti nativi ammessi","reference_inapplicable":"Riferimenti non applicabili","reference_technical":"Riferimenti tecnici","reference_unassigned":"Riferimenti non assegnati","reference_unresolved":"Riferimenti non risolti","identity_confirmed":"Identità confermata","scope_confirmed":"Ambito delle proprietà confermato","Expected references":"Riferimenti previsti","registry_without_physical_mapping":"Registro senza associazione fisica","timestamp_unconfirmed":"Data e ora non confermate"}};
const FUNCTION_GROUP_COPY={"en":{"function_activation":"Configured activation","function_external_switch":"External activation switch","function_thermostat_1":"Thermostat 1","function_thermostat_2":"Thermostat 2","function_thermostat_3":"Thermostat 3","function_thermostat_4":"Thermostat 4","function_thermostat_5":"Thermostat 5","function_thermostat_switch":"Thermostat switch","function_differential":"Differential temperature","function_flow":"Flow condition","function_reference_logic":"Reference relay logic","function_timing":"Timing","function_target":"Target temperature","function_mixer":"Mixer","function_meter_inputs":"Meter inputs","function_sensor_1":"Sensor 1","function_sensor_2":"Sensor 2","function_sensor_3":"Sensor 3","function_sensor_4":"Sensor 4","function_conditions":"Function inputs & conditions","function_heat_source":"Heat source","function_heat_sink":"Heat sink","function_target_sensor":"Target sensor","function_pump":"Circulation pump","function_operating_switch":"Operating mode switch","function_manual_heat_input":"Manual heating input","function_thermostat_a":"Thermostat a","function_thermostat_b":"Thermostat b","function_thermostat_sensor":"Thermostat sensor","function_differential_source":"Differential source","function_differential_sink":"Differential sink","function_assigned_output":"Assigned output","function_reference_relay":"Reference relay","function_solar_flow_sensor":"Solar flow sensor","function_solar_return_sensor":"Solar return sensor","function_holiday_excess_output":"Holiday excess heat output","function_holiday_excess_sensor":"Holiday excess heat sensor","function_maximum_store_selection":"Maximum-store selection","function_screed_circuits":"Screed-drying circuits","function_heat_exchanger_pump":"Heat exchanger circulation pump","meter_measured_flow":"Measured flow enabled","meter_fixed_flow":"Fixed flow rate","meter_medium":"Heat transfer fluid","meter_concentration":"Antifreeze concentration","meter_alternative_display":"Alternative display enabled","meter_display_unit":"Alternative display unit","meter_display_factor":"Alternative display factor","meter_reference_enabled":"Reference relay enabled"},"nl":{"function_activation":"Ingestelde activiteit","function_external_switch":"Externe activeringsschakelaar","function_thermostat_1":"Thermostaat 1","function_thermostat_2":"Thermostaat 2","function_thermostat_3":"Thermostaat 3","function_thermostat_4":"Thermostaat 4","function_thermostat_5":"Thermostaat 5","function_thermostat_switch":"Thermostaatschakelaar","function_differential":"Temperatuurverschil","function_flow":"Debietvoorwaarde","function_reference_logic":"Referentierelaislogica","function_timing":"Tijden","function_target":"Doeltemperatuur","function_mixer":"Mengklep","function_meter_inputs":"Meteringangen","function_sensor_1":"Sensor 1","function_sensor_2":"Sensor 2","function_sensor_3":"Sensor 3","function_sensor_4":"Sensor 4","function_conditions":"Functie-ingangen en voorwaarden","function_heat_source":"Warmtebron","function_heat_sink":"Warmteafnemer","function_target_sensor":"Doelsensor","function_pump":"Circulatiepomp","function_operating_switch":"Bedrijfsmodusschakelaar","function_manual_heat_input":"Ingang handmatige opwarming","function_thermostat_a":"Thermostaat a","function_thermostat_b":"Thermostaat b","function_thermostat_sensor":"Thermostaatsensor","function_differential_source":"Verschilregeling bron","function_differential_sink":"Verschilregeling afnemer","function_assigned_output":"Toegewezen uitgang","function_reference_relay":"Referentierelais","function_solar_flow_sensor":"Solar aanvoersensor","function_solar_return_sensor":"Solar retoursensor","function_holiday_excess_output":"Vakantie-overwarmte uitgang","function_holiday_excess_sensor":"Vakantie-overwarmte sensor","function_maximum_store_selection":"Selectie maximale opslag","function_screed_circuits":"Vloerdroogkringen","function_heat_exchanger_pump":"Warmtewisselaarcirculatiepomp","meter_measured_flow":"Gemeten debiet ingeschakeld","meter_fixed_flow":"Vast debiet","meter_medium":"Warmtedragende vloeistof","meter_concentration":"Antivriesconcentratie","meter_alternative_display":"Alternatieve weergave ingeschakeld","meter_display_unit":"Alternatieve weergave-eenheid","meter_display_factor":"Alternatieve weergavefactor","meter_reference_enabled":"Referentierelais ingeschakeld"},"fr":{"function_activation":"Activation configurée","function_external_switch":"Interrupteur d’activation externe","function_thermostat_1":"Thermostat 1","function_thermostat_2":"Thermostat 2","function_thermostat_3":"Thermostat 3","function_thermostat_4":"Thermostat 4","function_thermostat_5":"Thermostat 5","function_thermostat_switch":"Contact du thermostat","function_differential":"Différence de température","function_flow":"Condition de débit","function_reference_logic":"Logique des relais de référence","function_timing":"Temporisations","function_target":"Température cible","function_mixer":"Mélangeur","function_meter_inputs":"Entrées du compteur","function_sensor_1":"Sonde 1","function_sensor_2":"Sonde 2","function_sensor_3":"Sonde 3","function_sensor_4":"Sonde 4","function_conditions":"Entrées et conditions de fonction","function_heat_source":"Source de chaleur","function_heat_sink":"Récepteur de chaleur","function_target_sensor":"Sonde cible","function_pump":"Pompe de circulation","function_operating_switch":"Sélecteur de mode de fonctionnement","function_manual_heat_input":"Entrée de chauffage manuel","function_thermostat_a":"Thermostat a","function_thermostat_b":"Thermostat b","function_thermostat_sensor":"Sonde du thermostat","function_differential_source":"Source différentielle","function_differential_sink":"Récepteur différentiel","function_assigned_output":"Sortie affectée","function_reference_relay":"Relais de référence","function_solar_flow_sensor":"Sonde départ solaire","function_solar_return_sensor":"Sonde retour solaire","function_holiday_excess_output":"Sortie évacuation de chaleur en vacances","function_holiday_excess_sensor":"Sonde évacuation de chaleur en vacances","function_maximum_store_selection":"Sélection des ballons à température maximale","function_screed_circuits":"Circuits de séchage de chape","function_heat_exchanger_pump":"Pompe de circulation de l’échangeur","meter_measured_flow":"Débit mesuré activé","meter_fixed_flow":"Débit fixe","meter_medium":"Fluide caloporteur","meter_concentration":"Concentration antigel","meter_alternative_display":"Affichage alternatif activé","meter_display_unit":"Unité d’affichage alternative","meter_display_factor":"Facteur d’affichage alternatif","meter_reference_enabled":"Relais de référence activé"},"de":{"function_activation":"Konfigurierte Aktivierung","function_external_switch":"Externer Aktivierungsschalter","function_thermostat_1":"Thermostat 1","function_thermostat_2":"Thermostat 2","function_thermostat_3":"Thermostat 3","function_thermostat_4":"Thermostat 4","function_thermostat_5":"Thermostat 5","function_thermostat_switch":"Thermostatschalter","function_differential":"Temperaturdifferenz","function_flow":"Volumenstrombedingung","function_reference_logic":"Bezugsrelaislogik","function_timing":"Zeitbedingungen","function_target":"Zieltemperatur","function_mixer":"Mischer","function_meter_inputs":"Zählereingänge","function_sensor_1":"Sensor 1","function_sensor_2":"Sensor 2","function_sensor_3":"Sensor 3","function_sensor_4":"Sensor 4","function_conditions":"Funktionseingänge und Bedingungen","function_heat_source":"Wärmequelle","function_heat_sink":"Wärmesenke","function_target_sensor":"Zielsensor","function_pump":"Umwälzpumpe","function_operating_switch":"Betriebsartenschalter","function_manual_heat_input":"Eingang manuelle Aufheizung","function_thermostat_a":"Thermostat a","function_thermostat_b":"Thermostat b","function_thermostat_sensor":"Thermostatsensor","function_differential_source":"Differenzquelle","function_differential_sink":"Differenzsenke","function_assigned_output":"Zugewiesener Ausgang","function_reference_relay":"Bezugsrelais","function_solar_flow_sensor":"Solar-Vorlaufsensor","function_solar_return_sensor":"Solar-Rücklaufsensor","function_holiday_excess_output":"Urlaub Überwärmeabfuhr Ausgang","function_holiday_excess_sensor":"Urlaub Überwärmeabfuhr Sensor","function_maximum_store_selection":"Speicherauswahl Maximaltemperatur","function_screed_circuits":"Estrichtrocknungs-Heizkreise","function_heat_exchanger_pump":"Wärmetauscher-Umwälzpumpe","meter_measured_flow":"Gemessener Volumenstrom aktiviert","meter_fixed_flow":"Fester Volumenstrom","meter_medium":"Wärmeträgermedium","meter_concentration":"Frostschutzkonzentration","meter_alternative_display":"Alternativanzeige aktiviert","meter_display_unit":"Alternative Anzeigeeinheit","meter_display_factor":"Alternativer Anzeigefaktor","meter_reference_enabled":"Bezugsrelais aktiviert"},"it":{"function_activation":"Attivazione configurata","function_external_switch":"Interruttore di attivazione esterno","function_thermostat_1":"Termostato 1","function_thermostat_2":"Termostato 2","function_thermostat_3":"Termostato 3","function_thermostat_4":"Termostato 4","function_thermostat_5":"Termostato 5","function_thermostat_switch":"Interruttore del termostato","function_differential":"Differenza di temperatura","function_flow":"Condizione di portata","function_reference_logic":"Logica relè di riferimento","function_timing":"Temporizzazioni","function_target":"Temperatura obiettivo","function_mixer":"Miscelatore","function_meter_inputs":"Ingressi contatore","function_sensor_1":"Sensore 1","function_sensor_2":"Sensore 2","function_sensor_3":"Sensore 3","function_sensor_4":"Sensore 4","function_conditions":"Ingressi e condizioni della funzione","function_heat_source":"Sorgente termica","function_heat_sink":"Utenza termica","function_target_sensor":"Sensore obiettivo","function_pump":"Pompa di circolazione","function_operating_switch":"Selettore modalità operativa","function_manual_heat_input":"Ingresso riscaldamento manuale","function_thermostat_a":"Termostato a","function_thermostat_b":"Termostato b","function_thermostat_sensor":"Sonda termostato","function_differential_source":"Sorgente differenziale","function_differential_sink":"Pozzo differenziale","function_assigned_output":"Uscita assegnata","function_reference_relay":"Relè di riferimento","function_solar_flow_sensor":"Sonda mandata solare","function_solar_return_sensor":"Sonda ritorno solare","function_holiday_excess_output":"Uscita dissipazione calore vacanze","function_holiday_excess_sensor":"Sonda dissipazione calore vacanze","function_maximum_store_selection":"Selezione accumuli temperatura massima","function_screed_circuits":"Circuiti asciugatura massetto","function_heat_exchanger_pump":"Pompa di circolazione dello scambiatore","meter_measured_flow":"Portata misurata attivata","meter_fixed_flow":"Portata fissa","meter_medium":"Fluido termovettore","meter_concentration":"Concentrazione antigelo","meter_alternative_display":"Visualizzazione alternativa attivata","meter_display_unit":"Unità di visualizzazione alternativa","meter_display_factor":"Fattore di visualizzazione alternativo","meter_reference_enabled":"Relè di riferimento attivato"}};
const RUNTIME_STATUS_COPY={
  en:{runtime_status:"Runtime status",runtime_Frei:"Free",runtime_Unbekannt:"Unknown",runtime_HandAus:"Manual off",runtime_HandMin:"Manual minimum",runtime_HandMax:"Manual maximum",runtime_HandEin:"Manual on",runtime_Deaktiviert:"Disabled",runtime_OK:"OK",runtime_Fehler:"Error",runtime_Inaktiv:"Inactive",runtime_Aktiv:"Active"},
  nl:{runtime_status:"Werkelijke bedrijfsstatus",runtime_Frei:"Vrij",runtime_Unbekannt:"Onbekend",runtime_HandAus:"Handmatig uit",runtime_HandMin:"Handmatig minimum",runtime_HandMax:"Handmatig maximum",runtime_HandEin:"Handmatig aan",runtime_Deaktiviert:"Gedeactiveerd",runtime_OK:"OK",runtime_Fehler:"Fout",runtime_Inaktiv:"Inactief",runtime_Aktiv:"Actief"},
  fr:{runtime_status:"État de fonctionnement",runtime_Frei:"Libre",runtime_Unbekannt:"Inconnu",runtime_HandAus:"Arrêt manuel",runtime_HandMin:"Minimum manuel",runtime_HandMax:"Maximum manuel",runtime_HandEin:"Marche manuelle",runtime_Deaktiviert:"Désactivé",runtime_OK:"OK",runtime_Fehler:"Erreur",runtime_Inaktiv:"Inactif",runtime_Aktiv:"Actif"},
  de:{runtime_status:"Betriebsstatus",runtime_Frei:"Frei",runtime_Unbekannt:"Unbekannt",runtime_HandAus:"Hand aus",runtime_HandMin:"Hand minimum",runtime_HandMax:"Hand maximum",runtime_HandEin:"Hand ein",runtime_Deaktiviert:"Deaktiviert",runtime_OK:"OK",runtime_Fehler:"Fehler",runtime_Inaktiv:"Inaktiv",runtime_Aktiv:"Aktiv"},
  it:{runtime_status:"Stato operativo",runtime_Frei:"Libero",runtime_Unbekannt:"Sconosciuto",runtime_HandAus:"Manuale spento",runtime_HandMin:"Minimo manuale",runtime_HandMax:"Massimo manuale",runtime_HandEin:"Manuale acceso",runtime_Deaktiviert:"Disattivato",runtime_OK:"OK",runtime_Fehler:"Errore",runtime_Inaktiv:"Inattivo",runtime_Aktiv:"Attivo"}
};
const OPERATION_MONITORING_KEYS=["runtime_reason","effective_flow_target","actual_dew_point","effective_demand_target","effective_drying_target","sd_card_absent","sd_card_present","sd_card_write_error","sd_card_unrecognized","sd_card_unformatted","sd_card_full","sd_card_write_protected","sd_card_remaining_days"];
const HEATING_REASON_KEYS=["Frei","Laufzeit","Deaktiviert","Defekt","Autojustierung","RthAus","Schornsteinfeger","BwVorrang","Frostschutz","Party","Sommer","FvAus","HkAus","Nachtbetrieb","Tagbetrieb","Urlaub","Estrich","Blockierschutz","Kuehlung","Ueberwaermeabfuhr","Pause","FeuchteNotAus"];
const OPERATION_MONITORING_LABELS={
 en:["Operating reason","Effective flow target","Dew point","Effective heat demand target","Effective screed-drying target","SD card absent","SD card present","SD card write error","SD card unrecognized","SD card unformatted","SD card full","SD card write protected","Recording days remaining"],
 nl:["Bedrijfsreden","Actuele aanvoertemperatuursetpoint","Dauwpunt","Actuele warmtevraagsetpoint","Actuele dekvloerdroogtemperatuur","SD-kaart afwezig","SD-kaart aanwezig","SD-kaart schrijffout","SD-kaart onbekend","SD-kaart niet geformatteerd","SD-kaart vol","SD-kaart schrijfbeveiligd","Resterende registratiedagen"],
 fr:["Motif de fonctionnement","Consigne de départ effective","Point de rosée","Consigne de demande de chaleur effective","Consigne effective de séchage de chape","Carte SD absente","Carte SD présente","Erreur d’écriture carte SD","Carte SD inconnue","Carte SD non formatée","Carte SD pleine","Carte SD protégée en écriture","Jours d’enregistrement restants"],
 de:["Betriebsgrund","Wirksamer Vorlaufsollwert","Taupunkt","Wirksamer Anforderungssollwert","Wirksamer Estrichtrocknungssollwert","SD-Karte fehlt","SD-Karte vorhanden","SD-Karte Schreibfehler","SD-Karte unbekannt","SD-Karte unformatiert","SD-Karte voll","SD-Karte schreibgeschützt","Verbleibende Aufzeichnungstage"],
 it:["Motivo operativo","Setpoint di mandata effettivo","Punto di rugiada","Setpoint effettivo richiesta calore","Setpoint effettivo asciugatura massetto","Scheda SD assente","Scheda SD presente","Errore scrittura scheda SD","Scheda SD sconosciuta","Scheda SD non formattata","Scheda SD piena","Scheda SD protetta da scrittura","Giorni di registrazione rimanenti"]
};
const HEATING_REASON_LABELS={
 en:["Free","Runtime","Disabled","Fault","Auto adjustment","Room thermostat off","Chimney sweep","Hot water priority","Frost protection","Party","Summer","Remote adjuster off","Heating circuit off","Night operation","Day operation","Holiday","Screed drying","Anti-blocking","Cooling","Excess heat dissipation","Pause","Humidity emergency stop"],
 nl:["Vrij","Looptijd","Gedeactiveerd","Defect","Automatische afstelling","Kamerthermostaat uit","Schoorsteenveger","SWW-voorrang","Vorstbeveiliging","Party","Zomer","Afstandsregelaar uit","Verwarmingskring uit","Nachtbedrijf","Dagbedrijf","Vakantie","Dekvloer drogen","Antiblokkering","Koeling","Overwarmteafvoer","Pauze","Noodstop vochtigheid"],
 fr:["Libre","Durée de marche","Désactivé","Défaut","Ajustement automatique","Thermostat ambiant arrêté","Ramoneur","Priorité eau chaude","Protection antigel","Fête","Été","Réglage à distance arrêté","Circuit arrêté","Mode nuit","Mode jour","Vacances","Séchage de chape","Anti-blocage","Refroidissement","Dissipation de chaleur excédentaire","Pause","Arrêt d’urgence humidité"],
 de:["Frei","Laufzeit","Deaktiviert","Defekt","Autojustierung","Raumthermostat aus","Schornsteinfeger","Brauchwasservorrang","Frostschutz","Party","Sommer","Fernversteller aus","Heizkreis aus","Nachtbetrieb","Tagbetrieb","Urlaub","Estrichtrocknung","Blockierschutz","Kühlung","Überwärmeabfuhr","Pause","Feuchte-Not-Aus"],
 it:["Libero","Tempo di funzionamento","Disattivato","Guasto","Regolazione automatica","Termostato ambiente spento","Spazzacamino","Priorità acqua calda","Protezione antigelo","Party","Estate","Regolatore remoto spento","Circuito spento","Funzionamento notturno","Funzionamento diurno","Vacanza","Asciugatura massetto","Antibloccaggio","Raffrescamento","Dissipazione calore eccessivo","Pausa","Arresto emergenza umidità"]
};
const OPERATION_MONITORING_COPY=Object.fromEntries(Object.keys(OPERATION_MONITORING_LABELS).map(lang=>[lang,Object.fromEntries([...OPERATION_MONITORING_KEYS.map((key,i)=>[key,OPERATION_MONITORING_LABELS[lang][i]]),...HEATING_REASON_KEYS.map((key,i)=>["reason_"+key,HEATING_REASON_LABELS[lang][i]])])]));
const CONTROLLER_MESSAGE_KEYS=["message_sensor_interruption","message_sensor_short_circuit","message_excessive_differential","message_night_circulation","message_reversed_flow_return","message_high_pressure","message_low_pressure","message_restarts","message_store_maximum","message_data_storage","message_real_time_clock","message_flow_monitoring"];
const CONTROLLER_MESSAGE_LABELS={
  en:["Sensor interruption","Sensor short circuit","Excessive temperature differential","Night circulation","Reversed flow/return","High pressure","Low pressure","Restarts","Maximum store temperature","Data storage","Real-time clock","Flow monitoring"],
  nl:["Sensoronderbreking","Sensorkortsluiting","Te groot temperatuurverschil","Nachtcirculatie","Aanvoer en retour omgewisseld","Overdruk","Onderdruk","Herstarts","Maximale buffertemperatuur","Gegevensopslag","Realtimeklok","Debietbewaking"],
  fr:["Coupure de sonde","Court-circuit de sonde","Écart de température excessif","Circulation nocturne","Départ et retour inversés","Surpression","Pression insuffisante","Redémarrages","Température maximale du ballon","Stockage des données","Horloge temps réel","Contrôle du débit"],
  de:["Sensorunterbrechung","Sensorkurzschluss","Temperaturdifferenz zu hoch","Nachtzirkulation","Vor- und Rücklauf vertauscht","Überdruck","Minderdruck","Neustarts","Maximale Speichertemperatur","Datenspeicher","Echtzeituhr","Volumenstromüberwachung"],
  it:["Interruzione sensore","Cortocircuito sensore","Differenziale di temperatura eccessivo","Circolazione notturna","Mandata e ritorno invertiti","Sovrapressione","Pressione insufficiente","Riavvii","Temperatura massima accumulo","Memoria dati","Orologio in tempo reale","Monitoraggio portata"],
};
const CONTROLLER_MESSAGE_SUFFIX={"en":["message present","new message"],"nl":["melding aanwezig","nieuwe melding"],"fr":["message présent","nouveau message"],"de":["Meldung vorhanden","neue Meldung"],"it":["messaggio presente","nuovo messaggio"]};
const CONTROLLER_MESSAGE_COPY=Object.fromEntries(Object.keys(CONTROLLER_MESSAGE_LABELS).map(lang=>[lang,Object.fromEntries(CONTROLLER_MESSAGE_KEYS.flatMap((key,i)=>[[key,CONTROLLER_MESSAGE_LABELS[lang][i]+" · "+CONTROLLER_MESSAGE_SUFFIX[lang][0]],[key+"_new",CONTROLLER_MESSAGE_LABELS[lang][i]+" · "+CONTROLLER_MESSAGE_SUFFIX[lang][1]]]))]));
const TEXT_SOURCES=[CONTROLLER_MESSAGE_COPY,OPERATION_MONITORING_COPY,RUNTIME_STATUS_COPY,FUNCTION_GROUP_COPY,CLEANUP_COPY,PAGE_COPY,CONNECTION_COPY,NATIVE_SLOT_COPY,RECOVERY_COPY,BACKUP_COPY,MENU_COPY,CALIBRATION_COPY,DIAGNOSTIC_COPY,CHANGE_COPY,OUTPUT_COPY,OBSERVATION_COPY,CONTRACT_COPY,EVIDENCE_COPY,TASK_COPY,RELATION_COPY,LIVE_COPY,OBJECT_COPY,WEEK_COPY,ENGINEERING_COPY,STATUS_COPY,COPY,UX_COPY,PUBLIC_COPY,NETWORK_COPY];
const TEXT=Object.fromEntries(["en","nl","fr","de","it"].map(lang=>[lang,Object.assign({},...TEXT_SOURCES.map(source=>source[lang]))]));
const LABELS={
  en:{"anlage wf# activity":"Arrangement function # · Activity","anlage wf# weekly timer enabled":"Arrangement function # · Weekly timer enabled","anlauf mode":"Startup mode","drainback befuellzeit":"Drainback filling time","drainback drainimpuls_dauer":"Drainback drain pulse duration","drainback drainimpuls_verzoegerung":"Drainback drain pulse delay","drainback erholungszeit":"Drainback recovery time","drainback initialisierungszeit":"Drainback initialization time","feststoffkessel modulation rise":"Solid-fuel boiler modulation rise","feststoffkessel sink maximum temperature":"Solid-fuel boiler sink maximum temperature","feststoffkessel source minimum temperature":"Solid-fuel boiler source minimum temperature","feststoffkessel switch-off differential":"Solid-fuel boiler switch-off differential","feststoffkessel switch-on differential":"Solid-fuel boiler switch-on differential","feststoffkessel target differential":"Solid-fuel boiler target differential","feststoffkessel target temperature":"Solid-fuel boiler target temperature","funktionsblock switch-off differential":"Function block switch-off differential","funktionsblock switch-on differential":"Function block switch-on differential","funktionsblock target differential":"Function block target differential","heating pumpe # manual mode":"Heating pump # · Manual mode","heating ventil # manual mode":"Heating valve # · Manual mode","heizung heizkreis# activity":"Heating circuit # · Activity","heizung heizkreis# nachheizung activity":"Heating circuit # · Supplementary heating activity","heizung heizkreis# raumthermostat# temporary activation":"Heating circuit # · Room thermostat # · Temporary activation","heizung heizkreis# raumthermostat# weekly timer enabled":"Heating circuit # · Room thermostat # · Weekly timer enabled","heizung heizkreis# weekly timer enabled":"Heating circuit # · Weekly timer enabled","heizung wf# activity":"Heating function # · Activity","heizung wf# weekly timer enabled":"Heating function # · Weekly timer enabled","nachlauf mode":"Run-on mode","ruecklaufanhebung switch-off differential":"Return temperature boost switch-off differential","ruecklaufanhebung switch-on differential":"Return temperature boost switch-on differential","solar sp# activity":"Solar store # · Activity","solar wf# activity":"Solar function # · Activity","solar wf# bereitschaft activity":"Solar function # · Standby activity","solar wf# bypass activity":"Solar function # · Bypass activity","solar wf# csbypass activity":"Solar function # · CS bypass activity","solar wf# drainback activity":"Solar function # · Drainback activity","solar wf# roehrenkollektor activity":"Solar function # · Tube collector activity","solar wf# zieltemperatur activity":"Solar function # · Target temperature activity","waermeaustausch modulation rise":"Heat exchange modulation rise","waermeaustausch sink maximum temperature":"Heat exchange sink maximum temperature","waermeaustausch source minimum temperature":"Heat exchange source minimum temperature","waermeaustausch switch-off differential":"Heat exchange switch-off differential","waermeaustausch switch-on differential":"Heat exchange switch-on differential","waermeaustausch target differential":"Heat exchange target differential","wmz# activity":"Heat meter # · Activity"},
  nl:{"configured mode":"Bedrijfsmodus","configured mode (including coupled circuits)":"Bedrijfsmodus (inclusief gekoppelde circuits)","day correction":"Dagcorrectie","night correction":"Nachtcorrectie","heating curve":"Stooklijn","thermostat 1 on":"Thermostaat 1 inschakeltemperatuur","thermostat 1 off":"Thermostaat 1 uitschakeltemperatuur","thermostat 2 on":"Thermostaat 2 inschakeltemperatuur","thermostat 2 off":"Thermostaat 2 uitschakeltemperatuur","automatic daylight saving time":"Automatische zomertijd","power":"Vermogen","temperature":"Temperatuur","energy":"Energie","mixer target temperature":"Mengklepdoeltemperatuur","return mixing target differential":"Retourmengverschil","summer switch-off temperature":"Zomeruitschakeltemperatuur","dhw loading pump overrun enabled":"Naloop laadpomp warm water ingeschakeld","dhw loading pump overrun":"Nalooptijd laadpomp warm water","circulation temperature":"Circulatietemperatuur","dhw preheat differential":"Voorverwarmingsverschil warm water","dhw preheat differential enabled":"Voorverwarmingsverschil warm water ingeschakeld","summer cut-off enabled":"Zomeruitschakeling ingeschakeld","summer cut-off mode":"Zomeruitschakelmodus","energy saving enabled":"Energiebesparing ingeschakeld","automatic holiday participation":"Automatisch vakantieprogramma","target temperature enabled":"Doeltemperatuur ingeschakeld","solid fuel target temperature enabled":"Doeltemperatuur vaste brandstof ingeschakeld","dhw off during holiday":"Warm water uit tijdens vakantie","supplementary heating":"Bijverwarming","supplementary heating mode":"Bijverwarmingsmodus","dhw heating mode":"Verwarmingsmodus warm water","weekly timer mode":"Weekprogramm modus","cooling trigger":"Koeltrigger","minimum temperature enabled":"Minimumtemperatuur ingeschakeld","dhw priority":"Voorrang warm water","manual mode":"Handbediening","minimum runtime":"Minimale bedrijfstijd","minimum runtime enabled":"Minimale bedrijfstijd ingeschakeld","solid fuel suppression":"Blokkering door vastebrandstofverwarming","twin pump runtime":"Bedrijfstijd dubbele pomp","loading on temperature":"Laadinschakeltemperatuur","loading off temperature":"Laaduitschakeltemperatuur","constant flow setpoint":"Vaste aanvoertemperatuur","room setpoint":"Gewenste kamertemperatuur","room hysteresis":"Kamerhysterese","room setback":"Nachtverlaging","room thermostat":"Kamerthermostaat","solar holiday":"Zonnefunctie vakantie","solar standby":"Zonnefunctie stand-by","store cooling":"Boilerkoeling","store cooling differential":"Temperatuurverschil boilerkoeling","collector cooling limit":"Grens collectorkoeling","cooling priority":"Koelvoorrang","resol program reference":"RESOL-programmaverwijzing","solar function":"Zonnefunctie","solar exchanger":"Zonnewarmtewisselaar","solar bypass":"Zonnebypass","solar tube collector":"Vacuümbuiscollector","heating demand":"Warmtevraag","heating pump":"Verwarmingspomp","heating valve":"Verwarmingsklep","hqm":"Warmtemeter","relay":"Relais","analog output":"Analoge uitgang","holiday store":"Vakantieboiler","alternative display":"Alternatieve weergave","alternative display unit":"Alternatieve weergave-eenheid","alternative display conversion factor":"Omrekenfactor alternatieve weergave","display temperature unit":"Temperatuureenheid","display flow unit":"Debieteenheid","display pressure unit":"Drukeenheid","display energy unit":"Energie-eenheid","invert controller display":"Regelaarscherm omkeren","sd card logging interval":"SD-kaart registratie-interval","sd card logging method":"SD-kaart registratiemethode","controller-wide holiday remaining days":"Resterende vakantiedagen (hele regelaar)","loading priority":"Laadvoorrang","maximum temperature":"Maximumtemperatuur","minimum temperature":"Minimumtemperatuur","target temperature":"Doeltemperatuur","temperature target":"Doeltemperatuur","maximum":"Maximum","minimum":"Minimum","mixer interval":"Mengklepinterval","mixer hysteresis":"Mengklephysterese","restart delay":"Herstartvertraging","restart delay enabled":"Herstartvertraging ingeschakeld","reference logic enabled":"Referentielogica ingeschakeld","reference logic":"Referentielogica","dhw":"Warm water","day heating cut-off":"Dagverwarmingsgrens","night heating cut-off":"Nachtverwarmingsgrens","heating limit day period start":"Begin dagperiode verwarmingsgrens","heating limit day period end":"Einde dagperiode verwarmingsgrens","room influence factor":"Kamerinvloedsfactor","room deviation aggregation":"Aggregatie kamerafwijking","room thermostat heating-off option":"Kamerthermostaatoptie verwarming uit","cooling daily timer enabled":"Dagprogramma koeling ingeschakeld","solar loading mode":"Zonnelaadmodus","solar holiday cooling mode":"Vakantiekoelmodus zonne-installatie","solar pump startup pulse duration":"Startpulsduur zonnepomp","solar loading break speed enabled":"Pompsnelheid laadpauze ingeschakeld","solar pump delay enabled":"Zonnepompvertraging ingeschakeld","solar spread loading temperature differential":"Temperatuurverschil gespreid laden","solar spread loading enabled":"Gespreid laden ingeschakeld","differential":"Temperatuurverschil","rise":"Stijging","start":"Begin","end":"Einde","target":"Doelwaarde","flow predicate":"Debietvoorwaarde","pump minimum speed":"Minimaal pomptoerental","pump maximum speed":"Maximaal pomptoerental","automatic holiday participation (including coupled circuits)":"Automatisch vakantieprogramma (inclusief gekoppelde circuits)","heat exchange hysteresis":"Warmtewisselaarhysterese","return mixing differential":"Retourmengverschil","anlage wf# activity":"Controllerfunctie # · Activiteit","anlage wf# weekly timer enabled":"Controllerfunctie # · Weekprogramma ingeschakeld","anlauf mode":"Aanloopmodus","backup suppression set-temperature condition":"Doeltemperatuurvoorwaarde blokkering naverwarming","circulation break time":"Circulatiepauze","circulation demand delay":"Vertraging circulatievraag","circulation runtime":"Circulatieduur","circulation temperature off":"Uitschakeltemperatuur circulatie","circulation temperature on":"Inschakeltemperatuur circulatie","constant cooling flow target":"Vaste koelaanvoertemperatuur","cooling timer end":"Einde koelprogramma","cooling timer start":"Begin koelprogramma","correction interval":"Correctie-interval","dhw preheat delay":"Vertraging voorverwarming warm water","dhw preheat differential off":"Uitschakelverschil voorverwarming warm water","dhw preheat differential on":"Inschakelverschil voorverwarming warm water","dhw preheat speed step":"Toerentalstap voorverwarming warm water","dhw preheat speed-regulation hysteresis":"Hysterese toerentalregeling voorverwarming warm water","dhw preheat start speed":"Starttoerental voorverwarming warm water","dhw preheat temperature target":"Doeltemperatuur voorverwarming warm water","dhw solar off enabled":"Zonneblokkering warm water ingeschakeld","dhw solar off set-temperature condition":"Doeltemperatuurvoorwaarde zonneblokkering warm water","differential enabled":"Temperatuurverschilregeling ingeschakeld","differential off":"Uitschakelverschil","differential on":"Inschakelverschil","drainback befuellzeit":"Drainback vultijd","drainback drain pulse enabled":"Drainback leeglooppuls ingeschakeld","drainback drainimpuls_dauer":"Drainback leeglooppulsduur","drainback drainimpuls_verzoegerung":"Drainback leeglooppulsvertraging","drainback erholungszeit":"Drainback hersteltijd","drainback initialisierungszeit":"Drainback initialisatietijd","energy saving off differential":"Uitschakelverschil energiebesparing","energy saving pause":"Energiebesparingspauze","energy saving runtime":"Bedrijfstijd energiebesparing","feststoffkessel modulation rise":"Modulatiestijging vastebrandstofketel","feststoffkessel sink maximum temperature":"Maximumtemperatuur afnemer vastebrandstofketel","feststoffkessel source minimum temperature":"Minimumtemperatuur bron vastebrandstofketel","feststoffkessel switch-off differential":"Uitschakelverschil vastebrandstofketel","feststoffkessel switch-on differential":"Inschakelverschil vastebrandstofketel","feststoffkessel target differential":"Doelverschil vastebrandstofketel","feststoffkessel target temperature":"Doeltemperatuur vastebrandstofketel","flow correction hysteresis":"Hysterese aanvoercorrectie","flow predicate off":"Uitschakelvoorwaarde debiet","flow predicate on":"Inschakelvoorwaarde debiet","flow target offset":"Aanvoertemperatuurcorrectie","function block rise":"Stijging functieblok","funktionsblock switch-off differential":"Uitschakelverschil functieblok","funktionsblock switch-on differential":"Inschakelverschil functieblok","funktionsblock target differential":"Doelverschil functieblok","heat exchanger circulation pump idle duration":"Rustduur circulatiepomp warmtewisselaar","heat exchanger circulation pump idle mode enabled":"Rustmodus circulatiepomp warmtewisselaar ingeschakeld","heat exchanger circulation pump overrun":"Nalooptijd circulatiepomp warmtewisselaar","heat exchanger circulation pump run-on enabled":"Naloop circulatiepomp warmtewisselaar ingeschakeld","heat exchanger circulation pump speed":"Toerental circulatiepomp warmtewisselaar","heating pumpe # manual mode":"Verwarmingspomp # · Handbediening","heating ventil # manual mode":"Verwarmingsklep # · Handbediening","heizung heizkreis# activity":"Verwarmingscircuit # · Activiteit","heizung heizkreis# nachheizung activity":"Verwarmingscircuit # · Bijverwarmingsactiviteit","heizung heizkreis# raumthermostat# temporary activation":"Verwarmingscircuit # · Kamerthermostaat # · Tijdelijke activering","heizung heizkreis# raumthermostat# weekly timer enabled":"Verwarmingscircuit # · Kamerthermostaat # · Weekprogramma ingeschakeld","heizung heizkreis# weekly timer enabled":"Verwarmingscircuit # · Weekprogramma ingeschakeld","heizung wf# activity":"Verwarmingsfunctie # · Activiteit","heizung wf# weekly timer enabled":"Verwarmingsfunctie # · Weekprogramma ingeschakeld","internal heating circuit return mixing":"Retourmenging intern verwarmingscircuit","irradiation duration":"Instralingsduur","irradiation threshold":"Instralingsdrempel","linear cooling flow point #":"Lineair koelaanvoerpunt #","linear cooling outdoor point #":"Lineair buitenkoelpunt #","linear flow point #":"Lineair aanvoerpunt #","linear outdoor point #":"Lineair buitenpunt #","manual heating input option":"Optie ingang handmatige verwarming","minimum speed":"Minimumtoerental","mixer hysteresis off":"Uitschakelhysterese mengklep","mixer hysteresis on":"Inschakelhysterese mengklep","nachlauf mode":"Naloopmodus","off differential":"Uitschakelverschil","on differential":"Inschakelverschil","operating mode switch off option":"Optie bedrijfsmodusschakelaar uit","outdoor cooling threshold":"Buitentemperatuurdrempel koeling","overrun duration":"Naloopduur","overrun temperature":"Nalooptemperatuur","parallel relay delay":"Vertraging parallelrelais","parallel relay delay enabled":"Vertraging parallelrelais ingeschakeld","parallel relay overrun":"Naloop parallelrelais","parallel relay overrun enabled":"Naloop parallelrelais ingeschakeld","pause":"Pauze","return mixing differential off":"Uitschakelverschil retourmenging","return mixing differential on":"Inschakelverschil retourmenging","return mixing mixer interval":"Mengklepinterval retourmenging","return mixing mixer runtime":"Mengkleplooptijd retourmenging","room control initial flow temperature":"Initiële aanvoertemperatuur kamerregeling","ruecklaufanhebung switch-off differential":"Uitschakelverschil retourverhoging","ruecklaufanhebung switch-on differential":"Inschakelverschil retourverhoging","run-on":"Naloop","runtime":"Bedrijfstijd","solar circulation time":"Zonnecirculatietijd","solar cs bypass delay":"Vertraging zonne-CS-bypass","solar cs bypass irradiation":"Instraling zonne-CS-bypass","solar holiday store cooling differential off":"Vakantie zonne-installatie · Uitschakelverschil boilerkoeling","solar holiday store cooling differential on":"Vakantie zonne-installatie · Inschakelverschil boilerkoeling","solar loading break":"Zonnelaadpauze","solar loading break speed":"Toerental zonnelaadpauze","solar pump delay":"Zonnepompvertraging","solar rise":"Zonnestijging","solar sp# activity":"Zonneboiler # · Activiteit","solar standby store cooling differential off":"Stand-by zonne-installatie · Uitschakelverschil boilerkoeling","solar standby store cooling differential on":"Stand-by zonne-installatie · Inschakelverschil boilerkoeling","solar target temperature":"Zonnedoeltemperatuur","solar wf# activity":"Zonnefunctie # · Activiteit","solar wf# bereitschaft activity":"Zonnefunctie # · Stand-byactiviteit","solar wf# bypass activity":"Zonnefunctie # · Bypassactiviteit","solar wf# csbypass activity":"Zonnefunctie # · CS-bypassactiviteit","solar wf# drainback activity":"Zonnefunctie # · Drainbackactiviteit","solar wf# roehrenkollektor activity":"Zonnefunctie # · Vacuümbuiscollectoractiviteit","solar wf# zieltemperatur activity":"Zonnefunctie # · Doeltemperatuuractiviteit","solid fuel mixer close differential":"Sluitverschil mengklep vaste brandstof","solid fuel mixer interval":"Mengklepinterval vaste brandstof","solid fuel mixer open differential":"Openverschil mengklep vaste brandstof","start duration":"Startduur","start optimization enabled":"Startoptimalisatie ingeschakeld","start temperature":"Starttemperatuur","stop optimization enabled":"Stopoptimalisatie ingeschakeld","store hysteresis":"Boilerhysterese","supplementary heating blocking":"Blokkering bijverwarming","supplementary heating differential off":"Uitschakelverschil bijverwarming","supplementary heating differential on":"Inschakelverschil bijverwarming","supplementary heating early start":"Vervroegde start bijverwarming","supplementary heating solar off enabled":"Zonneblokkering bijverwarming ingeschakeld","supplementary heating solar off set-temperature condition":"Doeltemperatuurvoorwaarde zonneblokkering bijverwarming","target differential":"Doelverschil","thermostat # enabled":"Thermostaat # ingeschakeld","thermostat # off":"Thermostaat # uitschakeltemperatuur","thermostat # on":"Thermostaat # inschakeltemperatuur","voltage correction":"Spanningscorrectie","waermeaustausch modulation rise":"Modulatiestijging warmte-uitwisseling","waermeaustausch sink maximum temperature":"Maximumtemperatuur afnemer warmte-uitwisseling","waermeaustausch source minimum temperature":"Minimumtemperatuur bron warmte-uitwisseling","waermeaustausch switch-off differential":"Uitschakelverschil warmte-uitwisseling","waermeaustausch switch-on differential":"Inschakelverschil warmte-uitwisseling","waermeaustausch target differential":"Doelverschil warmte-uitwisseling","wmz# activity":"Warmtemeter # · Activiteit"},
  fr:{"configured mode":"Mode configuré","configured mode (including coupled circuits)":"Mode configuré (circuits couplés inclus)","day correction":"Correction de jour","night correction":"Correction de nuit","heating curve":"Courbe de chauffe","thermostat 1 on":"Thermostat 1 température d’enclenchement","thermostat 1 off":"Thermostat 1 température d’arrêt","thermostat 2 on":"Thermostat 2 température d’enclenchement","thermostat 2 off":"Thermostat 2 température d’arrêt","automatic daylight saving time":"Heure d’été automatique","power":"Puissance","temperature":"Température","energy":"Énergie","mixer target temperature":"Consigne du mélangeur","return mixing target differential":"Différentiel du mélange de retour","summer switch-off temperature":"Température d’arrêt été","dhw loading pump overrun enabled":"Post-circulation de charge ECS activée","dhw loading pump overrun":"Durée de post-circulation de charge ECS","circulation temperature":"Température de circulation","dhw preheat differential":"Différentiel de préchauffage ECS","dhw preheat differential enabled":"Différentiel de préchauffage ECS activé","summer cut-off enabled":"Arrêt été activé","summer cut-off mode":"Mode arrêt été","energy saving enabled":"Économie d’énergie activée","automatic holiday participation":"Programme vacances automatique","target temperature enabled":"Consigne activée","solid fuel target temperature enabled":"Consigne combustible solide activée","dhw off during holiday":"ECS arrêtée pendant les vacances","supplementary heating":"Chauffage d’appoint","supplementary heating mode":"Mode chauffage d’appoint","dhw heating mode":"Mode chauffage ECS","weekly timer mode":"Mode programme hebdomadaire","cooling trigger":"Déclenchement du refroidissement","minimum temperature enabled":"Température minimale activée","dhw priority":"Priorité ECS","manual mode":"Commande manuelle","minimum runtime":"Durée minimale de fonctionnement","minimum runtime enabled":"Durée minimale de fonctionnement activée","solid fuel suppression":"Blocage par chauffage à combustible solide","twin pump runtime":"Durée de fonctionnement pompe double","loading on temperature":"Température d’enclenchement de charge","loading off temperature":"Température d’arrêt de charge","constant flow setpoint":"Consigne de départ constante","room setpoint":"Consigne ambiante","room hysteresis":"Hystérésis ambiante","room setback":"Abaissement ambiant","room thermostat":"Thermostat d’ambiance","solar holiday":"Solaire vacances","solar standby":"Solaire veille","store cooling":"Refroidissement du ballon","store cooling differential":"Différentiel de refroidissement du ballon","collector cooling limit":"Limite de refroidissement du capteur","cooling priority":"Priorité de refroidissement","resol program reference":"Référence de programme RESOL","solar function":"Fonction solaire","solar exchanger":"Échangeur solaire","solar bypass":"Bypass solaire","solar tube collector":"Capteur tubulaire","heating demand":"Demande de chauffage","heating pump":"Pompe de chauffage","heating valve":"Vanne de chauffage","hqm":"Compteur de chaleur","relay":"Relais","analog output":"Sortie analogique","holiday store":"Ballon en vacances","alternative display":"Affichage alternatif","alternative display unit":"Unité d’affichage alternative","alternative display conversion factor":"Facteur de conversion de l’affichage alternatif","display temperature unit":"Unité de température","display flow unit":"Unité de débit","display pressure unit":"Unité de pression","display energy unit":"Unité d’énergie","invert controller display":"Inverser l’écran du régulateur","sd card logging interval":"Intervalle d’enregistrement sur carte SD","sd card logging method":"Méthode d’enregistrement sur carte SD","controller-wide holiday remaining days":"Jours de vacances restants (régulateur entier)","loading priority":"Priorité de charge","maximum temperature":"Température maximale","minimum temperature":"Température minimale","target temperature":"Température cible","temperature target":"Température cible","maximum":"Maximum","minimum":"Minimum","mixer interval":"Intervalle du mélangeur","mixer hysteresis":"Hystérésis du mélangeur","restart delay":"Délai de redémarrage","restart delay enabled":"Délai de redémarrage activé","reference logic enabled":"Logique de référence activée","reference logic":"Logique de référence","dhw":"Eau chaude","day heating cut-off":"Seuil d’arrêt du chauffage de jour","night heating cut-off":"Seuil d’arrêt du chauffage de nuit","heating limit day period start":"Début de la période de jour du seuil de chauffage","heating limit day period end":"Fin de la période de jour du seuil de chauffage","room influence factor":"Facteur d’influence ambiante","room deviation aggregation":"Agrégation des écarts ambiants","room thermostat heating-off option":"Option d’arrêt du chauffage par thermostat d’ambiance","cooling daily timer enabled":"Programme journalier de refroidissement activé","solar loading mode":"Mode de charge solaire","solar holiday cooling mode":"Mode de refroidissement solaire en vacances","solar pump startup pulse duration":"Durée de l’impulsion de démarrage de la pompe solaire","solar loading break speed enabled":"Vitesse en pause de charge activée","solar pump delay enabled":"Temporisation de la pompe solaire activée","solar spread loading temperature differential":"Différentiel de température de charge répartie","solar spread loading enabled":"Charge répartie activée","differential":"Différentiel","rise":"Augmentation","start":"Début","end":"Fin","target":"Consigne","flow predicate":"Condition de débit","pump minimum speed":"Vitesse minimale de pompe","pump maximum speed":"Vitesse maximale de pompe","automatic holiday participation (including coupled circuits)":"Programme vacances automatique (circuits couplés inclus)","heat exchange hysteresis":"Hystérésis de l’échangeur","return mixing differential":"Différentiel de mélange de retour","anlage wf# activity":"Fonction du régulateur # · Activité","anlage wf# weekly timer enabled":"Fonction du régulateur # · Programme hebdomadaire activé","anlauf mode":"Mode de démarrage","backup suppression set-temperature condition":"Condition de consigne du blocage de l’appoint","circulation break time":"Durée de pause de circulation","circulation demand delay":"Délai de demande de circulation","circulation runtime":"Durée de circulation","circulation temperature off":"Température d’arrêt de circulation","circulation temperature on":"Température d’enclenchement de circulation","constant cooling flow target":"Consigne constante de départ froid","cooling timer end":"Fin du programme de refroidissement","cooling timer start":"Début du programme de refroidissement","correction interval":"Intervalle de correction","dhw preheat delay":"Délai de préchauffage ECS","dhw preheat differential off":"Différentiel d’arrêt de préchauffage ECS","dhw preheat differential on":"Différentiel d’enclenchement de préchauffage ECS","dhw preheat speed step":"Pas de vitesse de préchauffage ECS","dhw preheat speed-regulation hysteresis":"Hystérésis de régulation de vitesse du préchauffage ECS","dhw preheat start speed":"Vitesse de démarrage du préchauffage ECS","dhw preheat temperature target":"Consigne de préchauffage ECS","dhw solar off enabled":"Blocage solaire ECS activé","dhw solar off set-temperature condition":"Condition de consigne du blocage solaire ECS","differential enabled":"Régulation différentielle activée","differential off":"Différentiel d’arrêt","differential on":"Différentiel d’enclenchement","drainback befuellzeit":"Durée de remplissage drainback","drainback drain pulse enabled":"Impulsion de vidange drainback activée","drainback drainimpuls_dauer":"Durée de l’impulsion de vidange drainback","drainback drainimpuls_verzoegerung":"Délai de l’impulsion de vidange drainback","drainback erholungszeit":"Temps de récupération drainback","drainback initialisierungszeit":"Durée d’initialisation drainback","energy saving off differential":"Différentiel d’arrêt de l’économie d’énergie","energy saving pause":"Pause d’économie d’énergie","energy saving runtime":"Durée de fonctionnement en économie d’énergie","feststoffkessel modulation rise":"Augmentation de modulation de la chaudière à combustible solide","feststoffkessel sink maximum temperature":"Température maximale du récepteur de la chaudière à combustible solide","feststoffkessel source minimum temperature":"Température minimale de la source de la chaudière à combustible solide","feststoffkessel switch-off differential":"Différentiel d’arrêt de la chaudière à combustible solide","feststoffkessel switch-on differential":"Différentiel d’enclenchement de la chaudière à combustible solide","feststoffkessel target differential":"Différentiel cible de la chaudière à combustible solide","feststoffkessel target temperature":"Consigne de la chaudière à combustible solide","flow correction hysteresis":"Hystérésis de correction du départ","flow predicate off":"Condition d’arrêt du débit","flow predicate on":"Condition d’enclenchement du débit","flow target offset":"Décalage de consigne de départ","function block rise":"Augmentation du bloc de fonctions","funktionsblock switch-off differential":"Différentiel d’arrêt du bloc de fonctions","funktionsblock switch-on differential":"Différentiel d’enclenchement du bloc de fonctions","funktionsblock target differential":"Différentiel cible du bloc de fonctions","heat exchanger circulation pump idle duration":"Durée de repos de la pompe de circulation de l’échangeur","heat exchanger circulation pump idle mode enabled":"Mode repos de la pompe de circulation de l’échangeur activé","heat exchanger circulation pump overrun":"Post-circulation de la pompe de l’échangeur","heat exchanger circulation pump run-on enabled":"Post-circulation de la pompe de l’échangeur activée","heat exchanger circulation pump speed":"Vitesse de la pompe de circulation de l’échangeur","heating pumpe # manual mode":"Pompe de chauffage # · Commande manuelle","heating ventil # manual mode":"Vanne de chauffage # · Commande manuelle","heizung heizkreis# activity":"Circuit de chauffage # · Activité","heizung heizkreis# nachheizung activity":"Circuit de chauffage # · Activité de l’appoint","heizung heizkreis# raumthermostat# temporary activation":"Circuit de chauffage # · Thermostat d’ambiance # · Activation temporaire","heizung heizkreis# raumthermostat# weekly timer enabled":"Circuit de chauffage # · Thermostat d’ambiance # · Programme hebdomadaire activé","heizung heizkreis# weekly timer enabled":"Circuit de chauffage # · Programme hebdomadaire activé","heizung wf# activity":"Fonction de chauffage # · Activité","heizung wf# weekly timer enabled":"Fonction de chauffage # · Programme hebdomadaire activé","internal heating circuit return mixing":"Mélange de retour du circuit de chauffage interne","irradiation duration":"Durée d’irradiation","irradiation threshold":"Seuil d’irradiation","linear cooling flow point #":"Point de départ froid linéaire #","linear cooling outdoor point #":"Point extérieur de refroidissement linéaire #","linear flow point #":"Point de départ linéaire #","linear outdoor point #":"Point extérieur linéaire #","manual heating input option":"Option d’entrée de chauffage manuel","minimum speed":"Vitesse minimale","mixer hysteresis off":"Hystérésis d’arrêt du mélangeur","mixer hysteresis on":"Hystérésis d’enclenchement du mélangeur","nachlauf mode":"Mode de post-circulation","off differential":"Différentiel d’arrêt","on differential":"Différentiel d’enclenchement","operating mode switch off option":"Option d’arrêt du commutateur de mode","outdoor cooling threshold":"Seuil extérieur de refroidissement","overrun duration":"Durée de post-circulation","overrun temperature":"Température de post-circulation","parallel relay delay":"Délai du relais parallèle","parallel relay delay enabled":"Délai du relais parallèle activé","parallel relay overrun":"Post-fonctionnement du relais parallèle","parallel relay overrun enabled":"Post-fonctionnement du relais parallèle activé","pause":"Pause","return mixing differential off":"Différentiel d’arrêt du mélange de retour","return mixing differential on":"Différentiel d’enclenchement du mélange de retour","return mixing mixer interval":"Intervalle du mélangeur de retour","return mixing mixer runtime":"Durée de course du mélangeur de retour","room control initial flow temperature":"Température de départ initiale de la régulation ambiante","ruecklaufanhebung switch-off differential":"Différentiel d’arrêt du rehaussement de retour","ruecklaufanhebung switch-on differential":"Différentiel d’enclenchement du rehaussement de retour","run-on":"Post-circulation","runtime":"Durée de fonctionnement","solar circulation time":"Durée de circulation solaire","solar cs bypass delay":"Délai du bypass solaire CS","solar cs bypass irradiation":"Irradiation du bypass solaire CS","solar holiday store cooling differential off":"Vacances solaire · Différentiel d’arrêt du refroidissement du ballon","solar holiday store cooling differential on":"Vacances solaire · Différentiel d’enclenchement du refroidissement du ballon","solar loading break":"Pause de charge solaire","solar loading break speed":"Vitesse en pause de charge solaire","solar pump delay":"Délai de la pompe solaire","solar rise":"Augmentation solaire","solar sp# activity":"Ballon solaire # · Activité","solar standby store cooling differential off":"Veille solaire · Différentiel d’arrêt du refroidissement du ballon","solar standby store cooling differential on":"Veille solaire · Différentiel d’enclenchement du refroidissement du ballon","solar target temperature":"Consigne solaire","solar wf# activity":"Fonction solaire # · Activité","solar wf# bereitschaft activity":"Fonction solaire # · Activité de veille","solar wf# bypass activity":"Fonction solaire # · Activité du bypass","solar wf# csbypass activity":"Fonction solaire # · Activité du bypass CS","solar wf# drainback activity":"Fonction solaire # · Activité drainback","solar wf# roehrenkollektor activity":"Fonction solaire # · Activité du capteur tubulaire","solar wf# zieltemperatur activity":"Fonction solaire # · Activité de consigne","solid fuel mixer close differential":"Différentiel de fermeture du mélangeur combustible solide","solid fuel mixer interval":"Intervalle du mélangeur combustible solide","solid fuel mixer open differential":"Différentiel d’ouverture du mélangeur combustible solide","start duration":"Durée de démarrage","start optimization enabled":"Optimisation du démarrage activée","start temperature":"Température de démarrage","stop optimization enabled":"Optimisation de l’arrêt activée","store hysteresis":"Hystérésis du ballon","supplementary heating blocking":"Blocage du chauffage d’appoint","supplementary heating differential off":"Différentiel d’arrêt du chauffage d’appoint","supplementary heating differential on":"Différentiel d’enclenchement du chauffage d’appoint","supplementary heating early start":"Démarrage anticipé du chauffage d’appoint","supplementary heating solar off enabled":"Blocage solaire du chauffage d’appoint activé","supplementary heating solar off set-temperature condition":"Condition de consigne du blocage solaire du chauffage d’appoint","target differential":"Différentiel cible","thermostat # enabled":"Thermostat # activé","thermostat # off":"Thermostat # température d’arrêt","thermostat # on":"Thermostat # température d’enclenchement","voltage correction":"Correction de tension","waermeaustausch modulation rise":"Augmentation de modulation de l’échange thermique","waermeaustausch sink maximum temperature":"Température maximale du récepteur de l’échange thermique","waermeaustausch source minimum temperature":"Température minimale de la source de l’échange thermique","waermeaustausch switch-off differential":"Différentiel d’arrêt de l’échange thermique","waermeaustausch switch-on differential":"Différentiel d’enclenchement de l’échange thermique","waermeaustausch target differential":"Différentiel cible de l’échange thermique","wmz# activity":"Compteur de chaleur # · Activité"},
  de:{"configured mode":"Konfigurierte Betriebsart","configured mode (including coupled circuits)":"Konfigurierte Betriebsart (einschließlich gekoppelter Kreise)","day correction":"Tageskorrektur","night correction":"Nachtkorrektur","heating curve":"Heizkennlinie","thermostat 1 on":"Thermostat 1 ein","thermostat 1 off":"Thermostat 1 aus","thermostat 2 on":"Thermostat 2 ein","thermostat 2 off":"Thermostat 2 aus","automatic daylight saving time":"Automatische Sommerzeit","power":"Leistung","temperature":"Temperatur","energy":"Energie","mixer target temperature":"Mischersolltemperatur","return mixing target differential":"Soll-Temperaturdifferenz Rücklaufanhebung","summer switch-off temperature":"Sommer-Abschalttemperatur","dhw loading pump overrun enabled":"Warmwasser-Ladepumpennachlauf aktiviert","dhw loading pump overrun":"Warmwasser-Ladepumpennachlauf","circulation temperature":"Zirkulationstemperatur","dhw preheat differential":"Warmwasser-Vorwärmdifferenz","dhw preheat differential enabled":"Warmwasser-Vorwärmdifferenz aktiviert","summer cut-off enabled":"Sommerabschaltung aktiviert","summer cut-off mode":"Sommerabschaltmodus","energy saving enabled":"Energiesparfunktion aktiviert","automatic holiday participation":"Automatische Urlaubsteilnahme","target temperature enabled":"Solltemperatur aktiviert","solid fuel target temperature enabled":"Festbrennstoff-Solltemperatur aktiviert","dhw off during holiday":"Warmwasser im Urlaub aus","supplementary heating":"Nachheizung","supplementary heating mode":"Nachheizmodus","dhw heating mode":"Warmwasser-Heizmodus","weekly timer mode":"Wochenzeitmodus","cooling trigger":"Kühlanforderung","minimum temperature enabled":"Mindesttemperatur aktiviert","dhw priority":"Warmwasservorrang","manual mode":"Handbetrieb","minimum runtime":"Mindestlaufzeit","minimum runtime enabled":"Mindestlaufzeit aktiviert","solid fuel suppression":"Festbrennstoffunterdrückung","twin pump runtime":"Doppelpumpenlaufzeit","loading on temperature":"Lade-Einschalttemperatur","loading off temperature":"Lade-Ausschalttemperatur","constant flow setpoint":"Konstanter Vorlaufsollwert","room setpoint":"Raumsolltemperatur","room hysteresis":"Raumhysterese","room setback":"Raumabsenkung","room thermostat":"Raumthermostat","solar holiday":"Solarurlaub","solar standby":"Solarbereitschaft","store cooling":"Speicherkühlung","store cooling differential":"Speicherkühlungsdifferenz","collector cooling limit":"Kollektorkühlgrenze","cooling priority":"Kühlvorrang","resol program reference":"RESOL-Programmreferenz","solar function":"Solarfunktion","solar exchanger":"Solarwärmetauscher","solar bypass":"Solarbypass","solar tube collector":"Solarröhrenkollektor","heating demand":"Heizanforderung","heating pump":"Heizpumpe","heating valve":"Heizventil","hqm":"Wärmemengenzähler","relay":"Relais","analog output":"Analogausgang","holiday store":"Urlaubsspeicher","alternative display":"Alternative Anzeige","alternative display unit":"Alternative Anzeigeeinheit","alternative display conversion factor":"Umrechnungsfaktor alternative Anzeige","display temperature unit":"Anzeige-Temperatureinheit","display flow unit":"Anzeige-Volumenstromeinheit","display pressure unit":"Anzeige-Druckeinheit","display energy unit":"Anzeige-Energieeinheit","invert controller display":"Regleranzeige invertieren","sd card logging interval":"SD-Karten-Aufzeichnungsintervall","sd card logging method":"SD-Karten-Aufzeichnungsverfahren","controller-wide holiday remaining days":"Verbleibende Urlaubstage des Reglers","loading priority":"Ladevorrang","maximum temperature":"Maximaltemperatur","minimum temperature":"Mindesttemperatur","target temperature":"Solltemperatur","temperature target":"Temperatursollwert","maximum":"Maximum","minimum":"Minimum","mixer interval":"Mischerintervall","mixer hysteresis":"Mischerhysterese","restart delay":"Wiederanlaufverzögerung","restart delay enabled":"Wiederanlaufverzögerung aktiviert","reference logic enabled":"Referenzlogik aktiviert","reference logic":"Referenzlogik","dhw":"Warmwasser","day heating cut-off":"Heizgrenze Tag","night heating cut-off":"Heizgrenze Nacht","heating limit day period start":"Beginn Tagzeitraum Heizgrenze","heating limit day period end":"Ende Tagzeitraum Heizgrenze","room influence factor":"Raumeinflussfaktor","room deviation aggregation":"Zusammenfassung Raumabweichungen","room thermostat heating-off option":"Raumthermostat-Option Heizung aus","cooling daily timer enabled":"Tägliche Kühlzeitschaltuhr aktiviert","solar loading mode":"Solarlademodus","solar holiday cooling mode":"Solarurlaub-Kühlmodus","solar pump startup pulse duration":"Anlaufimpulsdauer Solarpumpe","solar loading break speed enabled":"Drehzahl Ladepause aktiviert","solar pump delay enabled":"Solarpumpenverzögerung aktiviert","solar spread loading temperature differential":"Spreizlade-Temperaturdifferenz","solar spread loading enabled":"Spreizladung aktiviert","differential":"Differenz","rise":"Anstieg","start":"Start","end":"Ende","target":"Sollwert","flow predicate":"Vorlaufbedingung","pump minimum speed":"Pumpenmindestdrehzahl","pump maximum speed":"Pumpenmaximaldrehzahl","automatic holiday participation (including coupled circuits)":"Automatische Urlaubsteilnahme (einschließlich gekoppelter Kreise)","heat exchange hysteresis":"Wärmeaustauschhysterese","return mixing differential":"Differenz Rücklaufanhebung","anlage wf# activity":"Anlagenfunktion # · Aktivität","anlage wf# weekly timer enabled":"Anlagenfunktion # · Wochenzeitschaltuhr aktiviert","anlauf mode":"Anlaufmodus","backup suppression set-temperature condition":"Solltemperaturbedingung Nachheizunterdrückung","circulation break time":"Zirkulationspausenzeit","circulation demand delay":"Zirkulationsanforderungsverzögerung","circulation runtime":"Zirkulationslaufzeit","circulation temperature off":"Zirkulations-Ausschalttemperatur","circulation temperature on":"Zirkulations-Einschalttemperatur","constant cooling flow target":"Konstanter Kühlvorlaufsollwert","cooling timer end":"Ende Kühlzeitprogramm","cooling timer start":"Beginn Kühlzeitprogramm","correction interval":"Korrekturintervall","dhw preheat delay":"Warmwasser-Vorwärmverzögerung","dhw preheat differential off":"Warmwasser-Vorwärm-Ausschaltdifferenz","dhw preheat differential on":"Warmwasser-Vorwärm-Einschaltdifferenz","dhw preheat speed step":"Warmwasser-Vorwärm-Drehzahlschritt","dhw preheat speed-regulation hysteresis":"Warmwasser-Vorwärm-Drehzahlregelhysterese","dhw preheat start speed":"Warmwasser-Vorwärm-Startdrehzahl","dhw preheat temperature target":"Warmwasser-Vorwärmsolltemperatur","dhw solar off enabled":"Warmwasser-Solarabschaltung aktiviert","dhw solar off set-temperature condition":"Solltemperaturbedingung Warmwasser-Solarabschaltung","differential enabled":"Differenz aktiviert","differential off":"Ausschaltdifferenz","differential on":"Einschaltdifferenz","drainback befuellzeit":"Drainback-Füllzeit","drainback drain pulse enabled":"Drainback-Entleerungsimpuls aktiviert","drainback drainimpuls_dauer":"Drainback-Entleerungsimpulsdauer","drainback drainimpuls_verzoegerung":"Drainback-Entleerungsimpulsverzögerung","drainback erholungszeit":"Drainback-Erholungszeit","drainback initialisierungszeit":"Drainback-Initialisierungszeit","energy saving off differential":"Energiespar-Ausschaltdifferenz","energy saving pause":"Energiesparpause","energy saving runtime":"Energiesparlaufzeit","feststoffkessel modulation rise":"Festbrennstoffkessel Modulationsanstieg","feststoffkessel sink maximum temperature":"Festbrennstoffkessel Maximaltemperatur Wärmesenke","feststoffkessel source minimum temperature":"Festbrennstoffkessel Mindesttemperatur Wärmequelle","feststoffkessel switch-off differential":"Festbrennstoffkessel Ausschaltdifferenz","feststoffkessel switch-on differential":"Festbrennstoffkessel Einschaltdifferenz","feststoffkessel target differential":"Festbrennstoffkessel Solldifferenz","feststoffkessel target temperature":"Festbrennstoffkessel Solltemperatur","flow correction hysteresis":"Vorlaufkorrekturhysterese","flow predicate off":"Vorlaufbedingung aus","flow predicate on":"Vorlaufbedingung ein","flow target offset":"Vorlaufsollwertversatz","function block rise":"Funktionsblock Anstieg","funktionsblock switch-off differential":"Funktionsblock Ausschaltdifferenz","funktionsblock switch-on differential":"Funktionsblock Einschaltdifferenz","funktionsblock target differential":"Funktionsblock Solldifferenz","heat exchanger circulation pump idle duration":"Wärmetauscher-Zirkulationspumpenstillstandszeit","heat exchanger circulation pump idle mode enabled":"Wärmetauscher-Zirkulationspumpenstillstand aktiviert","heat exchanger circulation pump overrun":"Wärmetauscher-Zirkulationspumpennachlauf","heat exchanger circulation pump run-on enabled":"Wärmetauscher-Zirkulationspumpennachlauf aktiviert","heat exchanger circulation pump speed":"Wärmetauscher-Zirkulationspumpendrehzahl","heating pumpe # manual mode":"Heizpumpe # · Handbetrieb","heating ventil # manual mode":"Heizventil # · Handbetrieb","heizung heizkreis# activity":"Heizkreis # · Aktivität","heizung heizkreis# nachheizung activity":"Heizkreis # · Nachheizaktivität","heizung heizkreis# raumthermostat# temporary activation":"Heizkreis # · Raumthermostat # · Temporäre Aktivierung","heizung heizkreis# raumthermostat# weekly timer enabled":"Heizkreis # · Raumthermostat # · Wochenzeitschaltuhr aktiviert","heizung heizkreis# weekly timer enabled":"Heizkreis # · Wochenzeitschaltuhr aktiviert","heizung wf# activity":"Heizfunktion # · Aktivität","heizung wf# weekly timer enabled":"Heizfunktion # · Wochenzeitschaltuhr aktiviert","internal heating circuit return mixing":"Interne Heizkreis-Rücklaufanhebung","irradiation duration":"Einstrahlungsdauer","irradiation threshold":"Einstrahlungsschwelle","linear cooling flow point #":"Linearer Kühlvorlaufpunkt #","linear cooling outdoor point #":"Linearer Kühlaußentemperaturpunkt #","linear flow point #":"Linearer Vorlaufpunkt #","linear outdoor point #":"Linearer Außentemperaturpunkt #","manual heating input option":"Option manueller Heizeingang","minimum speed":"Mindestdrehzahl","mixer hysteresis off":"Mischer-Ausschalthysterese","mixer hysteresis on":"Mischer-Einschalthysterese","nachlauf mode":"Nachlaufmodus","off differential":"Ausschaltdifferenz","on differential":"Einschaltdifferenz","operating mode switch off option":"Option Betriebsartenschalter aus","outdoor cooling threshold":"Außentemperatur-Kühlschwelle","overrun duration":"Nachlaufdauer","overrun temperature":"Nachlauftemperatur","parallel relay delay":"Parallelrelais-Verzögerung","parallel relay delay enabled":"Parallelrelais-Verzögerung aktiviert","parallel relay overrun":"Parallelrelais-Nachlauf","parallel relay overrun enabled":"Parallelrelais-Nachlauf aktiviert","pause":"Pause","return mixing differential off":"Rücklaufanhebung Ausschaltdifferenz","return mixing differential on":"Rücklaufanhebung Einschaltdifferenz","return mixing mixer interval":"Rücklaufanhebung Mischerintervall","return mixing mixer runtime":"Rücklaufanhebung Mischerlaufzeit","room control initial flow temperature":"Raumregelung Vorlaufstarttemperatur","ruecklaufanhebung switch-off differential":"Rücklaufanhebung Ausschaltdifferenz","ruecklaufanhebung switch-on differential":"Rücklaufanhebung Einschaltdifferenz","run-on":"Nachlauf","runtime":"Laufzeit","solar circulation time":"Solarzirkulationszeit","solar cs bypass delay":"Solar-CS-Bypass-Verzögerung","solar cs bypass irradiation":"Solar-CS-Bypass-Einstrahlung","solar holiday store cooling differential off":"Solarurlaub Speicherkühl-Ausschaltdifferenz","solar holiday store cooling differential on":"Solarurlaub Speicherkühl-Einschaltdifferenz","solar loading break":"Solarladepause","solar loading break speed":"Solarladepause Drehzahl","solar pump delay":"Solarpumpenverzögerung","solar rise":"Solaranstieg","solar sp# activity":"Solarspeicher # · Aktivität","solar standby store cooling differential off":"Solarbereitschaft Speicherkühl-Ausschaltdifferenz","solar standby store cooling differential on":"Solarbereitschaft Speicherkühl-Einschaltdifferenz","solar target temperature":"Solarsolltemperatur","solar wf# activity":"Solarfunktion # · Aktivität","solar wf# bereitschaft activity":"Solarfunktion # · Bereitschaftsaktivität","solar wf# bypass activity":"Solarfunktion # · Bypassaktivität","solar wf# csbypass activity":"Solarfunktion # · CS-Bypassaktivität","solar wf# drainback activity":"Solarfunktion # · Drainbackaktivität","solar wf# roehrenkollektor activity":"Solarfunktion # · Röhrenkollektoraktivität","solar wf# zieltemperatur activity":"Solarfunktion # · Solltemperaturaktivität","solid fuel mixer close differential":"Festbrennstoff Mischer-Schließdifferenz","solid fuel mixer interval":"Festbrennstoff Mischerintervall","solid fuel mixer open differential":"Festbrennstoff Mischer-Öffnungsdifferenz","start duration":"Startdauer","start optimization enabled":"Einschaltoptimierung aktiviert","start temperature":"Starttemperatur","stop optimization enabled":"Ausschaltoptimierung aktiviert","store hysteresis":"Speicherhysterese","supplementary heating blocking":"Nachheizsperre","supplementary heating differential off":"Nachheiz-Ausschaltdifferenz","supplementary heating differential on":"Nachheiz-Einschaltdifferenz","supplementary heating early start":"Nachheizung Frühstart","supplementary heating solar off enabled":"Nachheizunterdrückung Solar aktiviert","supplementary heating solar off set-temperature condition":"Solltemperaturbedingung solare Nachheizunterdrückung","target differential":"Solldifferenz","thermostat # enabled":"Thermostat # aktiviert","thermostat # off":"Thermostat # aus","thermostat # on":"Thermostat # ein","voltage correction":"Spannungskorrektur","waermeaustausch modulation rise":"Wärmeaustausch Modulationsanstieg","waermeaustausch sink maximum temperature":"Wärmeaustausch Maximaltemperatur Wärmesenke","waermeaustausch source minimum temperature":"Wärmeaustausch Mindesttemperatur Wärmequelle","waermeaustausch switch-off differential":"Wärmeaustausch Ausschaltdifferenz","waermeaustausch switch-on differential":"Wärmeaustausch Einschaltdifferenz","waermeaustausch target differential":"Wärmeaustausch Solldifferenz","wmz# activity":"Wärmemengenzähler # · Aktivität"},
  it:{"configured mode":"Modalità configurata","configured mode (including coupled circuits)":"Modalità configurata (inclusi circuiti accoppiati)","day correction":"Correzione diurna","night correction":"Correzione notturna","heating curve":"Curva di riscaldamento","thermostat 1 on":"Termostato 1 acceso","thermostat 1 off":"Termostato 1 spento","thermostat 2 on":"Termostato 2 acceso","thermostat 2 off":"Termostato 2 spento","automatic daylight saving time":"Ora legale automatica","power":"Potenza","temperature":"Temperatura","energy":"Energia","mixer target temperature":"Temperatura obiettivo miscelatore","return mixing target differential":"Differenziale obiettivo miscelazione ritorno","summer switch-off temperature":"Temperatura di spegnimento estivo","dhw loading pump overrun enabled":"Postfunzionamento pompa carico ACS abilitato","dhw loading pump overrun":"Postfunzionamento pompa carico ACS","circulation temperature":"Temperatura di ricircolo","dhw preheat differential":"Differenziale preriscaldo ACS","dhw preheat differential enabled":"Differenziale preriscaldo ACS abilitato","summer cut-off enabled":"Spegnimento estivo abilitato","summer cut-off mode":"Modalità spegnimento estivo","energy saving enabled":"Risparmio energetico abilitato","automatic holiday participation":"Partecipazione automatica alla vacanza","target temperature enabled":"Temperatura obiettivo abilitata","solid fuel target temperature enabled":"Temperatura obiettivo combustibile solido abilitata","dhw off during holiday":"ACS spenta durante la vacanza","supplementary heating":"Riscaldamento integrativo","supplementary heating mode":"Modalità riscaldamento integrativo","dhw heating mode":"Modalità riscaldamento ACS","weekly timer mode":"Modalità timer settimanale","cooling trigger":"Richiesta raffreddamento","minimum temperature enabled":"Temperatura minima abilitata","dhw priority":"Priorità ACS","manual mode":"Modalità manuale","minimum runtime":"Durata minima","minimum runtime enabled":"Durata minima abilitata","solid fuel suppression":"Inibizione combustibile solido","twin pump runtime":"Durata funzionamento pompe gemelle","loading on temperature":"Temperatura avvio carico","loading off temperature":"Temperatura arresto carico","constant flow setpoint":"Setpoint mandata costante","room setpoint":"Setpoint ambiente","room hysteresis":"Isteresi ambiente","room setback":"Riduzione temperatura ambiente","room thermostat":"Termostato ambiente","solar holiday":"Vacanza solare","solar standby":"Standby solare","store cooling":"Raffreddamento accumulo","store cooling differential":"Differenziale raffreddamento accumulo","collector cooling limit":"Limite raffreddamento collettore","cooling priority":"Priorità raffreddamento","resol program reference":"Riferimento programma RESOL","solar function":"Funzione solare","solar exchanger":"Scambiatore solare","solar bypass":"Bypass solare","solar tube collector":"Collettore a tubi solare","heating demand":"Richiesta riscaldamento","heating pump":"Pompa riscaldamento","heating valve":"Valvola riscaldamento","hqm":"Contatore di calore","relay":"Relè","analog output":"Uscita analogica","holiday store":"Accumulo vacanza","alternative display":"Visualizzazione alternativa","alternative display unit":"Unità di visualizzazione alternativa","alternative display conversion factor":"Fattore conversione visualizzazione alternativa","display temperature unit":"Unità temperatura visualizzata","display flow unit":"Unità portata visualizzata","display pressure unit":"Unità pressione visualizzata","display energy unit":"Unità energia visualizzata","invert controller display":"Inverti display regolatore","sd card logging interval":"Intervallo registrazione scheda SD","sd card logging method":"Metodo registrazione scheda SD","controller-wide holiday remaining days":"Giorni vacanza rimanenti del regolatore","loading priority":"Priorità carico","maximum temperature":"Temperatura massima","minimum temperature":"Temperatura minima","target temperature":"Temperatura obiettivo","temperature target":"Setpoint temperatura","maximum":"Massimo","minimum":"Minimo","mixer interval":"Intervallo miscelatore","mixer hysteresis":"Isteresi miscelatore","restart delay":"Ritardo riavvio","restart delay enabled":"Ritardo riavvio abilitato","reference logic enabled":"Logica di riferimento abilitata","reference logic":"Logica di riferimento","dhw":"ACS","day heating cut-off":"Limite riscaldamento diurno","night heating cut-off":"Limite riscaldamento notturno","heating limit day period start":"Inizio periodo diurno limite riscaldamento","heating limit day period end":"Fine periodo diurno limite riscaldamento","room influence factor":"Fattore influenza ambiente","room deviation aggregation":"Aggregazione scostamenti ambiente","room thermostat heating-off option":"Opzione termostato ambiente riscaldamento spento","cooling daily timer enabled":"Timer giornaliero raffreddamento abilitato","solar loading mode":"Modalità carico solare","solar holiday cooling mode":"Modalità raffreddamento vacanza solare","solar pump startup pulse duration":"Durata impulso avvio pompa solare","solar loading break speed enabled":"Velocità pausa carico solare abilitata","solar pump delay enabled":"Ritardo pompa solare abilitato","solar spread loading temperature differential":"Differenziale temperatura carico solare distribuito","solar spread loading enabled":"Carico solare distribuito abilitato","differential":"Differenziale","rise":"Incremento","start":"Inizio","end":"Fine","target":"Valore obiettivo","flow predicate":"Condizione di mandata","pump minimum speed":"Velocità minima pompa","pump maximum speed":"Velocità massima pompa","automatic holiday participation (including coupled circuits)":"Partecipazione automatica vacanza (inclusi circuiti accoppiati)","heat exchange hysteresis":"Isteresi scambio termico","return mixing differential":"Differenziale miscelazione ritorno","anlage wf# activity":"Funzione impianto # · Attività","anlage wf# weekly timer enabled":"Funzione impianto # · Timer settimanale abilitato","anlauf mode":"Modalità avvio","backup suppression set-temperature condition":"Condizione setpoint inibizione integrazione","circulation break time":"Durata pausa ricircolo","circulation demand delay":"Ritardo richiesta ricircolo","circulation runtime":"Durata ricircolo","circulation temperature off":"Temperatura arresto ricircolo","circulation temperature on":"Temperatura avvio ricircolo","constant cooling flow target":"Setpoint mandata raffreddamento costante","cooling timer end":"Fine timer raffreddamento","cooling timer start":"Inizio timer raffreddamento","correction interval":"Intervallo correzione","dhw preheat delay":"Ritardo preriscaldo ACS","dhw preheat differential off":"Differenziale arresto preriscaldo ACS","dhw preheat differential on":"Differenziale avvio preriscaldo ACS","dhw preheat speed step":"Incremento velocità preriscaldo ACS","dhw preheat speed-regulation hysteresis":"Isteresi regolazione velocità preriscaldo ACS","dhw preheat start speed":"Velocità iniziale preriscaldo ACS","dhw preheat temperature target":"Temperatura obiettivo preriscaldo ACS","dhw solar off enabled":"Spegnimento solare ACS abilitato","dhw solar off set-temperature condition":"Condizione setpoint spegnimento solare ACS","differential enabled":"Differenziale abilitato","differential off":"Differenziale arresto","differential on":"Differenziale avvio","drainback befuellzeit":"Tempo riempimento drainback","drainback drain pulse enabled":"Impulso svuotamento drainback abilitato","drainback drainimpuls_dauer":"Durata impulso svuotamento drainback","drainback drainimpuls_verzoegerung":"Ritardo impulso svuotamento drainback","drainback erholungszeit":"Tempo recupero drainback","drainback initialisierungszeit":"Tempo inizializzazione drainback","energy saving off differential":"Differenziale arresto risparmio energetico","energy saving pause":"Pausa risparmio energetico","energy saving runtime":"Durata risparmio energetico","feststoffkessel modulation rise":"Incremento modulazione caldaia combustibile solido","feststoffkessel sink maximum temperature":"Temperatura massima pozzo termico caldaia combustibile solido","feststoffkessel source minimum temperature":"Temperatura minima sorgente caldaia combustibile solido","feststoffkessel switch-off differential":"Differenziale arresto caldaia combustibile solido","feststoffkessel switch-on differential":"Differenziale avvio caldaia combustibile solido","feststoffkessel target differential":"Differenziale obiettivo caldaia combustibile solido","feststoffkessel target temperature":"Temperatura obiettivo caldaia combustibile solido","flow correction hysteresis":"Isteresi correzione mandata","flow predicate off":"Condizione mandata disattiva","flow predicate on":"Condizione mandata attiva","flow target offset":"Offset setpoint mandata","function block rise":"Incremento blocco funzione","funktionsblock switch-off differential":"Differenziale arresto blocco funzione","funktionsblock switch-on differential":"Differenziale avvio blocco funzione","funktionsblock target differential":"Differenziale obiettivo blocco funzione","heat exchanger circulation pump idle duration":"Durata inattività pompa ricircolo scambiatore","heat exchanger circulation pump idle mode enabled":"Modalità inattività pompa ricircolo scambiatore abilitata","heat exchanger circulation pump overrun":"Postfunzionamento pompa ricircolo scambiatore","heat exchanger circulation pump run-on enabled":"Postfunzionamento pompa ricircolo scambiatore abilitato","heat exchanger circulation pump speed":"Velocità pompa ricircolo scambiatore","heating pumpe # manual mode":"Pompa riscaldamento # · Modalità manuale","heating ventil # manual mode":"Valvola riscaldamento # · Modalità manuale","heizung heizkreis# activity":"Circuito riscaldamento # · Attività","heizung heizkreis# nachheizung activity":"Circuito riscaldamento # · Attività integrativa","heizung heizkreis# raumthermostat# temporary activation":"Circuito riscaldamento # · Termostato ambiente # · Attivazione temporanea","heizung heizkreis# raumthermostat# weekly timer enabled":"Circuito riscaldamento # · Termostato ambiente # · Timer settimanale abilitato","heizung heizkreis# weekly timer enabled":"Circuito riscaldamento # · Timer settimanale abilitato","heizung wf# activity":"Funzione riscaldamento # · Attività","heizung wf# weekly timer enabled":"Funzione riscaldamento # · Timer settimanale abilitato","internal heating circuit return mixing":"Miscelazione ritorno circuito riscaldamento interno","irradiation duration":"Durata irraggiamento","irradiation threshold":"Soglia irraggiamento","linear cooling flow point #":"Punto lineare mandata raffreddamento #","linear cooling outdoor point #":"Punto lineare temperatura esterna raffreddamento #","linear flow point #":"Punto lineare mandata #","linear outdoor point #":"Punto lineare temperatura esterna #","manual heating input option":"Opzione ingresso riscaldamento manuale","minimum speed":"Velocità minima","mixer hysteresis off":"Isteresi arresto miscelatore","mixer hysteresis on":"Isteresi avvio miscelatore","nachlauf mode":"Modalità postfunzionamento","off differential":"Differenziale arresto","on differential":"Differenziale avvio","operating mode switch off option":"Opzione spegnimento selettore modalità","outdoor cooling threshold":"Soglia temperatura esterna raffreddamento","overrun duration":"Durata postfunzionamento","overrun temperature":"Temperatura postfunzionamento","parallel relay delay":"Ritardo relè parallelo","parallel relay delay enabled":"Ritardo relè parallelo abilitato","parallel relay overrun":"Postfunzionamento relè parallelo","parallel relay overrun enabled":"Postfunzionamento relè parallelo abilitato","pause":"Pausa","return mixing differential off":"Differenziale arresto miscelazione ritorno","return mixing differential on":"Differenziale avvio miscelazione ritorno","return mixing mixer interval":"Intervallo miscelatore ritorno","return mixing mixer runtime":"Durata miscelatore ritorno","room control initial flow temperature":"Temperatura iniziale mandata regolazione ambiente","ruecklaufanhebung switch-off differential":"Differenziale arresto innalzamento ritorno","ruecklaufanhebung switch-on differential":"Differenziale avvio innalzamento ritorno","run-on":"Postfunzionamento","runtime":"Durata funzionamento","solar circulation time":"Tempo ricircolo solare","solar cs bypass delay":"Ritardo bypass solare CS","solar cs bypass irradiation":"Irraggiamento bypass solare CS","solar holiday store cooling differential off":"Differenziale arresto raffreddamento accumulo vacanza solare","solar holiday store cooling differential on":"Differenziale avvio raffreddamento accumulo vacanza solare","solar loading break":"Pausa carico solare","solar loading break speed":"Velocità pausa carico solare","solar pump delay":"Ritardo pompa solare","solar rise":"Incremento solare","solar sp# activity":"Accumulo solare # · Attività","solar standby store cooling differential off":"Differenziale arresto raffreddamento accumulo standby solare","solar standby store cooling differential on":"Differenziale avvio raffreddamento accumulo standby solare","solar target temperature":"Temperatura obiettivo solare","solar wf# activity":"Funzione solare # · Attività","solar wf# bereitschaft activity":"Funzione solare # · Attività standby","solar wf# bypass activity":"Funzione solare # · Attività bypass","solar wf# csbypass activity":"Funzione solare # · Attività bypass CS","solar wf# drainback activity":"Funzione solare # · Attività drainback","solar wf# roehrenkollektor activity":"Funzione solare # · Attività collettore a tubi","solar wf# zieltemperatur activity":"Funzione solare # · Attività temperatura obiettivo","solid fuel mixer close differential":"Differenziale chiusura miscelatore combustibile solido","solid fuel mixer interval":"Intervallo miscelatore combustibile solido","solid fuel mixer open differential":"Differenziale apertura miscelatore combustibile solido","start duration":"Durata avvio","start optimization enabled":"Ottimizzazione avvio abilitata","start temperature":"Temperatura avvio","stop optimization enabled":"Ottimizzazione arresto abilitata","store hysteresis":"Isteresi accumulo","supplementary heating blocking":"Blocco riscaldamento integrativo","supplementary heating differential off":"Differenziale arresto riscaldamento integrativo","supplementary heating differential on":"Differenziale avvio riscaldamento integrativo","supplementary heating early start":"Avvio anticipato riscaldamento integrativo","supplementary heating solar off enabled":"Inibizione solare riscaldamento integrativo abilitata","supplementary heating solar off set-temperature condition":"Condizione setpoint inibizione solare riscaldamento integrativo","target differential":"Differenziale obiettivo","thermostat # enabled":"Termostato # abilitato","thermostat # off":"Termostato # spento","thermostat # on":"Termostato # acceso","voltage correction":"Correzione tensione","waermeaustausch modulation rise":"Incremento modulazione scambio termico","waermeaustausch sink maximum temperature":"Temperatura massima pozzo scambio termico","waermeaustausch source minimum temperature":"Temperatura minima sorgente scambio termico","waermeaustausch switch-off differential":"Differenziale arresto scambio termico","waermeaustausch switch-on differential":"Differenziale avvio scambio termico","waermeaustausch target differential":"Differenziale obiettivo scambio termico","wmz# activity":"Contatore di calore # · Attività"}
};
const MODE_LABELS={"nl":{"AND":"EN","Activated":"Geactiveerd","Auto":"Auto","Average":"Gemiddelde","Both":"Beide","CO2":"CO₂","Coal":"Steenkool","Collector cooling":"Collectorkoeling","Cyclic (overwrite oldest)":"Cyclisch (oudste overschrijven)","Day":"Dag","Day/Night":"Dag/Nacht","Day/Off":"Dag/Uit","Deactivated":"Gedeactiveerd","Disabled":"Uitgeschakeld","External switch":"Externe schakelaar","Gallon":"Gallon","Gas":"Gas","Holiday":"Vakantie","Linear":"Lineair","Litre":"Liter","MBTU":"MBTU","Max":"Maximum","Maximum":"Maximum","Min":"Minimum","Minimum":"Minimum","NAND":"NIET-EN","NOR":"NIET-OF","Night":"Nacht","None":"Geen","OR":"OF","Off":"Uit","Oil":"Stookolie","On":"Aan","On/Off":"Aan/Uit","Outdoor":"Buiten","Pendulum":"Pendelladen","Successive":"Opeenvolgend","Summer":"Zomer","System cooling":"Systeemkoeling","Temperature":"Temperatuur","Thermostat":"Thermostaat","Time":"Tijd","Zone":"Zone","bar":"bar","kWh":"kWh","psi":"psi","°C":"°C","°F":"°F"},"fr":{"AND":"ET","Activated":"Activé","Auto":"Auto","Average":"Moyenne","Both":"Les deux","CO2":"CO₂","Coal":"Charbon","Collector cooling":"Refroidissement du capteur","Cyclic (overwrite oldest)":"Cyclique (écraser le plus ancien)","Day":"Jour","Day/Night":"Jour/Nuit","Day/Off":"Jour/Arrêt","Deactivated":"Désactivé","Disabled":"Désactivé","External switch":"Commutateur externe","Gallon":"Gallon","Gas":"Gaz","Holiday":"Vacances","Linear":"Linéaire","Litre":"Litre","MBTU":"MBTU","Max":"Maximum","Maximum":"Maximum","Min":"Minimum","Minimum":"Minimum","NAND":"NON-ET","NOR":"NON-OU","Night":"Nuit","None":"Aucun","OR":"OU","Off":"Arrêt","Oil":"Fioul","On":"Marche","On/Off":"Marche/Arrêt","Outdoor":"Extérieur","Pendulum":"Alternance","Successive":"Successif","Summer":"Été","System cooling":"Refroidissement du système","Temperature":"Température","Thermostat":"Thermostat","Time":"Temps","Zone":"Zone","bar":"bar","kWh":"kWh","psi":"psi","°C":"°C","°F":"°F"},"de":{"AND":"UND","Activated":"Aktiviert","Auto":"Auto","Average":"Mittelwert","Both":"Beide","CO2":"CO₂","Coal":"Kohle","Collector cooling":"Kollektorkühlung","Cyclic (overwrite oldest)":"Zyklisch (älteste überschreiben)","Day":"Tag","Day/Night":"Tag/Nacht","Day/Off":"Tag/Aus","Deactivated":"Deaktiviert","Disabled":"Deaktiviert","External switch":"Externer Schalter","Gallon":"Gallone","Gas":"Gas","Holiday":"Urlaub","Linear":"Linear","Litre":"Liter","MBTU":"MBTU","Max":"Maximum","Maximum":"Maximum","Min":"Minimum","Minimum":"Minimum","NAND":"NICHT-UND","NOR":"NICHT-ODER","Night":"Nacht","None":"Keine","OR":"ODER","Off":"Aus","Oil":"Heizöl","On":"Ein","On/Off":"Ein/Aus","Outdoor":"Außen","Pendulum":"Pendelladung","Successive":"Nacheinander","Summer":"Sommer","System cooling":"Systemkühlung","Temperature":"Temperatur","Thermostat":"Thermostat","Time":"Zeit","Zone":"Zone","bar":"bar","kWh":"kWh","psi":"psi","°C":"°C","°F":"°F"},"it":{"AND":"E","Activated":"Attivato","Auto":"Auto","Average":"Media","Both":"Entrambi","CO2":"CO₂","Coal":"Carbone","Collector cooling":"Raffreddamento collettore","Cyclic (overwrite oldest)":"Ciclico (sovrascrivi i più vecchi)","Day":"Giorno","Day/Night":"Giorno/Notte","Day/Off":"Giorno/Spento","Deactivated":"Disattivato","Disabled":"Disabilitato","External switch":"Interruttore esterno","Gallon":"Gallone","Gas":"Gas","Holiday":"Vacanza","Linear":"Lineare","Litre":"Litro","MBTU":"MBTU","Max":"Massimo","Maximum":"Massimo","Min":"Minimo","Minimum":"Minimo","NAND":"NON-E","NOR":"NON-O","Night":"Notte","None":"Nessuno","OR":"O","Off":"Spento","Oil":"Gasolio","On":"Acceso","On/Off":"Acceso/Spento","Outdoor":"Esterno","Pendulum":"Caricamento alternato","Successive":"Successivo","Summer":"Estate","System cooling":"Raffreddamento sistema","Temperature":"Temperatura","Thermostat":"Termostato","Time":"Tempo","Zone":"Zona","bar":"bar","kWh":"kWh","psi":"psi","°C":"°C","°F":"°F"}};
const DAYS=["Mo","Di","Mi","Do","Fr","Sa","So"];
const SECTIONS = ["overview","devices","settings","engineering","diagnostics"];
const escape = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const style = `
/* Shared application shell and native HA theme */
:host { display:block; container-type:inline-size; color:var(--primary-text-color); background:var(--primary-background-color); min-height:100%; font:inherit; }
* { box-sizing:border-box; }
main { max-width:1440px; margin:auto; padding:clamp(12px,3vw,32px); }
header { display:flex; gap:12px; align-items:center; flex-wrap:wrap; }
header select { min-width:0; max-width:100%; }
h1,h2,h3,p { overflow-wrap:anywhere; }
h1 { font-size:1.55rem; margin:0; }
h2 { font-size:1.1rem; margin:0 0 12px; }
h3 { font-size:1rem; margin:0 0 6px; }
p { line-height:1.45; }
nav { display:flex; gap:6px; flex-wrap:wrap; border-bottom:1px solid var(--divider-color); padding:12px 0; margin:10px 0 18px; }
.brand { width:192px; height:150px; object-fit:contain; flex:none; }
.brand-fallback { font-weight:700; font-size:1.55rem; }
.ha-menu { width:44px; height:44px; min-height:44px; flex:none; border-radius:50%; display:grid; place-items:center; padding:0; background:transparent; }
.ha-menu svg { width:24px; height:24px; pointer-events:none; }
/* Shared native controls, layout and typography */
button,input,select { font:inherit; color:inherit; background:var(--card-background-color); border:1px solid var(--divider-color); border-radius:8px; padding:9px; max-width:100%; }
button { cursor:pointer; min-height:40px; }
button:disabled { opacity:.5; cursor:not-allowed; }
button.active,button.primary { background:var(--primary-color); color:var(--text-primary-color,#fff); border-color:transparent; }
button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible { outline:2px solid var(--primary-color); outline-offset:2px; }
.grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr)); gap:14px; align-items:start; }
.card { padding:16px; border:1px solid var(--divider-color); border-radius:14px; background:var(--card-background-color); min-width:0; }
.line { display:flex; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap; padding:10px 0; border-bottom:1px solid var(--divider-color); }
.line:last-child { border:0; }
.inspect { padding:0; border:0; background:none; text-align:left; min-height:32px; color:var(--primary-color); overflow-wrap:anywhere; }
.inspect .value { display:block; color:var(--primary-text-color); }
.inspect:hover { text-decoration:underline; }
.value { font-weight:600; overflow-wrap:anywhere; }
.muted,small { color:var(--secondary-text-color); }
.warning,.inspect .value.warning { color:var(--warning-color,#aa6b00); }
.actions { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.grow { flex:1; min-width:0; }
.toolbar { margin:12px 0; display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
.notice { padding:8px 0; }
.notice:empty { display:none; }
.card>.toolbar:first-child { margin:0 0 8px; }
.card>.toolbar h2 { margin:0; }
[data-dashboard-body] > .card,[data-dashboard-body] > .grid { margin-top:12px; }
.card>details>summary { cursor:pointer; font-weight:600; }
h2 ha-icon,summary ha-icon { --mdc-icon-size:19px; vertical-align:middle; }
.card>details[open]>summary { margin-bottom:12px; }
.card>details>details { margin:8px 0; }
.subtle-note { font-size:.85rem; color:var(--secondary-text-color); margin:8px 0; }
a { color:var(--primary-color); }
/* Network cards and shared object identity */
.network { display:grid; gap:12px; }
.network-gateways { display:flex; justify-content:center; flex-wrap:wrap; gap:12px; }
.network-gateways .network-card { width:min(100%,260px); }
.network-connector { height:32px; width:100%; color:var(--divider-color); }
.network-columns { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:16px; align-items:start; }
.network-column { display:grid; gap:10px; }
.network-column h2 { margin:0; }
.network-card { border:1px solid var(--divider-color); border-left:4px solid var(--owner-accent,var(--divider-color)); border-radius:10px; background:var(--card-background-color); display:flex; align-items:stretch; min-width:0; }
.network-card.related { border-color:var(--owner-accent,var(--primary-color)); box-shadow:0 0 0 1px var(--owner-accent,var(--primary-color)); }
.network-select { display:block; border:0; flex:1; background:transparent; padding:8px 10px; text-align:left; min-width:0; }
.network-open { margin:6px 6px 6px 0; padding:6px 10px; border:0; background:transparent; align-self:end; }
.identity { display:flex; gap:10px; align-items:flex-start; min-width:0; }
.identity-icon { --mdc-icon-size:20px; flex:none; color:var(--owner-accent,var(--secondary-text-color)); margin-top:1px; }
.identity-copy { flex:1; min-width:0; display:grid; gap:3px; overflow-wrap:anywhere; }
.identity-name { font-size:1.03rem; font-weight:600; }
.identity-type,.identity-owner,.identity-serial { color:var(--secondary-text-color); font-size:.82rem; }
.identity-owner { color:var(--owner-accent,var(--secondary-text-color)); }
.status-dot { flex:none; width:10px; height:10px; border-radius:50%; margin-top:4px; background:var(--disabled-text-color,#9ca3af); }
.status-dot[data-status="active"] { background:var(--success-color,#16a34a); }
.status-dot[data-status="configured"] { background:var(--info-color,#2563eb); }
.identity-status { font-size:.82rem; color:var(--primary-text-color); }
.status-dot[data-status="inactive"] { background:var(--disabled-text-color,#9ca3af); }
.status-dot[data-status="unresolved"] { background:var(--warning-color,#d97706); }
.status-dot[data-status="unavailable"] { background:var(--error-color,#dc2626); }
.network-legend { display:flex; flex-wrap:wrap; gap:14px; font-size:.82rem; color:var(--secondary-text-color); }
.network-legend span,.visibility-filters label { display:inline-flex; align-items:center; gap:6px; }
.visibility-filters input { padding:0; }
.attention-list { margin:8px 0 14px; }
/* One object card and one set of foldable sections */
.device-list { display:grid; gap:12px; }
.device-card { border:1px solid var(--divider-color); border-left:4px solid var(--owner-accent,var(--divider-color)); border-radius:12px; background:var(--card-background-color); min-width:0; }
.device-card>summary,.object-group>summary { cursor:pointer; display:flex; align-items:center; justify-content:space-between; gap:10px; padding:10px 12px; list-style:none; }
[data-selected-object] { min-width:0; }
.device-card>summary::-webkit-details-marker,.object-group>summary::-webkit-details-marker { display:none; }
.device-card>summary::after,.object-group>summary::after { content:""; width:8px; height:8px; flex:none; border:solid currentColor; border-width:0 2px 2px 0; transform:rotate(45deg); margin:0 3px 4px; }
.device-card[open]>summary::after,.object-group[open]>summary::after { transform:rotate(225deg); margin:4px 3px 0; }
.device-card>summary .identity { flex:1; }
.device-card[open]>summary { border-bottom:1px solid var(--divider-color); }
.object-body { padding:14px; display:grid; gap:10px; }
.object-group { border:1px solid var(--divider-color); border-radius:9px; min-width:0; }
.object-group>summary { font-weight:600; padding:12px; }
.object-group-body { padding:0 12px 12px; min-width:0; }
.object-group .card { padding:12px; }
.entity-row { border:0; padding:7px 0; display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:center; gap:12px; }
.entity-row .grow { min-width:0; }
.entity-row .inspect { min-height:0; }
.entity-row .actions { justify-content:flex-end; min-width:0; }
.entity-row .actions:empty { display:none; }
.entity-row:has(.actions:empty) { grid-template-columns:minmax(0,1fr); }
.entity-row .actions input[type=number] { width:6.5rem; }
.entity-row .actions select { max-width:12rem; }
.entity-row .actions button { min-width:4rem; }
.function-measurements { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr)); gap:4px 16px; }
.function-measurements .inspect { color:var(--secondary-text-color); width:100%; }
.function-measurements .value { font-size:1.35rem; margin-top:4px; }
.function-condition { padding:8px 0; border-top:1px solid var(--divider-color); }
.function-condition:first-child { border-top:0; }
.function-condition h4 { margin:8px 0; }
.function-role-reading { display:flex; flex-wrap:wrap; align-items:center; gap:4px 12px; }
.function-role-reading .entity-row { flex:1 1 220px; min-width:0; }
.function-role-reading .value { font-size:1.15em; font-weight:600; }
.function-configuration .entity-row+.entity-row { border-top:1px solid var(--divider-color); }
.function-configuration .inspect { display:flex; align-items:center; justify-content:space-between; gap:12px; width:100%; color:var(--primary-text-color); }
.function-configuration .value { text-align:right; flex-shrink:0; max-width:50%; }
.relay-group { padding:12px 0; }
.relay-group+.relay-group { border-top:1px solid var(--divider-color); }
.relay-group:last-child { padding-bottom:0; }
.relay-group h3 { margin:0 0 4px; }
/* Existing Engineering, Diagnostics and weekly controls */
.technical { overflow:auto; max-height:65vh; }
pre { white-space:pre-wrap; overflow-wrap:anywhere; font-size:.85rem; }
.interval { display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin:8px 0; }
.interval input { max-width:135px; }
table { width:100%; border-collapse:collapse; text-align:left; font-size:.85rem; }
th,td { padding:8px; border-bottom:1px solid var(--divider-color); overflow-wrap:anywhere; }
@container (max-width:600px) {
  main { padding:12px; }
  .brand { width:150px; height:120px; }
  nav button { font-size:.9rem; padding:8px; }
  .card { padding:12px; }
  .network-columns { grid-template-columns:minmax(0,1fr); }
  .network-connector { height:18px; }
  .line { align-items:flex-start; }
  .actions { width:100%; }
  .entity-row { grid-template-columns:minmax(0,1fr); }
  .entity-row .actions { justify-content:flex-start; }
  .entity-row .actions select { max-width:100%; }
  .entity-row .actions input[type=number] { max-width:100%; }
  .function-role-reading .entity-row { flex-basis:min(100%,220px); }
  .network-open { min-width:0; overflow-wrap:anywhere; }
}
`;
class ResolDashboard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
    this.installations = [];
    this.tab = "overview";
    this.context = "";
    this.object = "";
    this.networkSelection = "";
    this.showInactive = false;
    this.showUnresolved = true;
    this.objectCategory = "all";
    this.objectQuery = "";
    this.renameObject = "";
    this.renameDraft = "";
    this.notice = "";
    this.loaded = false;
    this.loading = false;
    this.actions = new Map();
    this.report = null;
    this.query = "";
    this.filter = "all";
    this.page = 0;
    this.editor = null;
    this.protocolTests = new Map();
    this.brandUrl = "";
    this.brandTheme = null;
    this.shadowRoot.addEventListener("click", event => this.click(event));
    this.shadowRoot.addEventListener("change", event => this.change(event));
    this.shadowRoot.addEventListener("toggle",event=>{
      if(event.target.matches?.("[data-engineering-discovery],[data-engineering-functions],[data-engineering-mapping]")&&event.target.open&&!event.target.querySelector("[data-inventory-content]"))this.render();
      if(event.target.matches?.("[data-object-technical]")&&event.target.open&&!event.target.querySelector("[data-technical-content]"))this.render();
    },true);
    this.shadowRoot.addEventListener("input", event => {
      if(event.target.id==="rename-input")this.renameDraft=event.target.value;
      if(event.target.id==="object-search"){this.objectQuery=event.target.value;this.render();}
      if(event.target.id==="technical-search"){this.query=event.target.value;this.page=0;this.renderInventory();}
      if(event.target.id==="protocol-script"){const state=this.protocolState();state.script=event.target.value;state.confirmed=false;const confirm=this.shadowRoot.querySelector("#protocol-confirm");if(confirm)confirm.checked=false;const start=this.shadowRoot.querySelector("[data-protocol-run]");if(start)start.disabled=state.running||state.checking||!state.checked||!state.script.trim()||!state.raw;}
    });
  }
  connectedCallback(){this.render();this.connectProjection(true);this.loadNativeLabels();this.loadBrand();}
  disconnectedCallback(){
    if(this.brandUrl)URL.revokeObjectURL(this.brandUrl);
    this.brandUrl="";this.brandTheme=null;
    const subscription=this.projectionSubscription;
    this.projectionSubscription=null;
    subscription?.unsubscribe?.();
    this.stopRegistrySubscription();
    this.projectionRevision=(this.projectionRevision||0)+1;
    this.projectionUnavailable=Boolean(this.loaded);
    this.loaded=false;this.loading=false;this.listRequest=null;this.failedSubscription=null;
    this.engineeringRequest=null;this.backupRequest=null;this.registryCleanup=null;
  }
  connectProjection(recover=false){
    if(!this._hass||this._hass.connected===false)return;
    this.subscribeProjection();
    if(!this.projectionSubscription&&!this.loaded&&(recover||!this.projectionUnavailable))this.load();
  }
  subscribeProjection(){
    const connection=this._hass?.connection;
    if(!connection)return;
    if(this.projectionSubscription?.connection===connection||this.failedSubscription===connection)return;
    this.projectionSubscription?.unsubscribe?.();
    if(!connection.subscribeMessage){this.subscribeRegistry();return;}
    this.stopRegistrySubscription();
    const subscription={connection};
    this.projectionSubscription=subscription;
    connection.subscribeMessage(update=>{
      if(this.isConnected&&this._hass?.connected!==false&&this.projectionSubscription===subscription){
        this.projectionRevision=(this.projectionRevision||0)+1;
        if(Array.isArray(update)){
          subscription.ready=true;
          this.applyProjection(update);
        }else if(!subscription.ready||!this.applyProjectionPatch(update)){
          // An explicit list or a reconnect can replace the patch baseline.
          // Reuse the native subscription's full initial snapshot, never guess.
          this.projectionSubscription=null;subscription.unsubscribe?.();
          this.projectionUnavailable=true;this.editor=null;this.engineeringRequest=null;this.backupRequest=null;this.registryCleanup=null;
          this.render();this.subscribeProjection();
        }
      }
    },{type:"deltasol/dashboard/subscribe",delta:true}).then(unsubscribe=>{
      if(this.isConnected&&this.projectionSubscription===subscription)subscription.unsubscribe=unsubscribe;else unsubscribe();
    }).catch(()=>{
      if(this.projectionSubscription===subscription){
        this.projectionSubscription=null;this.failedSubscription=connection;
        this.subscribeRegistry();this.load();
      }
    });
  }
  stopRegistrySubscription(){
    const subscription=this.registrySubscription;
    this.registrySubscription=null;
    if(this.registryTimer!=null)clearTimeout(this.registryTimer);
    this.registryTimer=null;
    subscription?.unsubscribe?.();
  }
  subscribeRegistry(){
    const connection=this._hass?.connection;
    if(!connection?.subscribeEvents||this.registrySubscription?.connection===connection)return;
    this.stopRegistrySubscription();
    const subscription={connection};
    this.registrySubscription=subscription;
    const current=()=>this.isConnected&&this._hass?.connected!==false&&this._hass?.connection===connection&&this.registrySubscription===subscription;
    connection.subscribeEvents(()=>{
      if(!current())return;
      if(this.registryTimer!=null)clearTimeout(this.registryTimer);
      this.registryTimer=setTimeout(()=>{this.registryTimer=null;if(current())this.load();},250);
    },"entity_registry_updated").then(unsubscribe=>{
      if(current())subscription.unsubscribe=unsubscribe;else unsubscribe();
    }).catch(()=>{if(this.registrySubscription===subscription)this.registrySubscription=null;});
  }
  set hass(hass) {
    const previous=this._hass;
    this._hass=hass;
    if(!this.isConnected)return;
    if(previous&&previous.user?.id!==hass.user?.id){
      this.stopRegistrySubscription();
      this.projectionSubscription?.unsubscribe?.();this.projectionSubscription=null;
      this.failedSubscription=null;this.listRequest=null;this.loading=false;
      this.projectionRevision=(this.projectionRevision||0)+1;
      this.installations=[];this.context="";this.object="";this.report=null;this.editor=null;
      this.engineeringRequest=null;this.backupRequest=null;this.registryCleanup=null;this.loaded=false;this.projectionUnavailable=false;
    }
    if(hass.connected===false){
      this.stopRegistrySubscription();
      this.engineeringRequest=null;this.backupRequest=null;this.registryCleanup=null;
      if(!this.projectionUnavailable){this.projectionUnavailable=true;this.render();}
      return;
    }
    const reconnect=previous?.connected===false||Boolean(previous&&previous.connection!==hass.connection);
    if(reconnect){
      this.stopRegistrySubscription();
      this.projectionRevision=(this.projectionRevision||0)+1;
      this.listRequest=null;this.loading=false;this.failedSubscription=null;
      this.projectionSubscription?.unsubscribe?.();this.projectionSubscription=null;
      this.projectionUnavailable=Boolean(this.loaded);this.loaded=false;
      this.engineeringRequest=null;this.backupRequest=null;this.registryCleanup=null;
    }
    this.connectProjection(reconnect);
    this.loadNativeLabels();
    this.loadBrand();
    if(!this.loaded||this.projectionUnavailable)return;
    if(this.tab==="diagnostics"&&this.current()?.engineering&&previous?.connection!==hass.connection)this.protocolRefresh(true);
    const rows=this.rows();
    // A focused inline control must not retain an obsolete native value,
    // input domain or enabled state while waiting for a projection event.
    const inline=this.shadowRoot?.activeElement?.dataset?.input;
    const inlineChanged=inline&&previous?.states?.[inline]!==hass.states?.[inline];
    if(inlineChanged)this.render();
    // Compatibility fallback for a connection without native subscriptions.
    if(!this.projectionSubscription&&!this.projectionUnavailable&&this.installations.some(installation=>installation.objects.some(asset=>asset.capabilities.some(row=>previous?.states?.[row.entity_id]!==hass.states?.[row.entity_id])))){this.load();return;}
    if(inlineChanged)return;
    if(this.editingNativeValue()){this.updateObservationLabels();return;}
    if(previous?.language!==hass.language){this.render();return;}
    const changed=rows.filter(row=>previous?.states?.[row.entity_id]!==hass.states?.[row.entity_id]);
    if(changed.length){
      if(this.renderedView===this.renderViewKey()&&changed.every(row=>this.numericObservationOnly(row,previous?.states?.[row.entity_id])))this.updateObservationLabels();
      else this.scheduleRender();
    }
  }
  renderViewKey(){return JSON.stringify([this.context,this.tab,this.tab==="devices"?"":this.object]);}
  numericObservationRow(row){
    // Outside Devices only ordinary measurements are value-only. Catalogue
    // parameter links and special health/function roles can affect structure.
    return row.kind==="sensor"&&row.depth==="status"&&!row.control&&!row.transport_only
      &&!this.isDiscoveryRow(row)&&row.role!=="function_inventory"
      &&(this.tab==="devices"||(!row.parameter&&(row.role==null||["measurement","temperature","power","energy","flow","actual_speed"].includes(row.role))));
  }
  numericObservationOnly(row,before){
    const after=this.state(row);
    // Same native metadata and valid numeric readings: only bound value
    // text changes. Anything structural retains normal reconciliation.
    return this.numericObservationRow(row)
      &&this.valid(row)&&before&&after
      &&typeof before.state==="string"&&before.state.trim()!==""&&Number.isFinite(Number(before.state))
      &&typeof after.state==="string"&&after.state.trim()!==""&&Number.isFinite(Number(after.state))
      &&this.sameObservationMetadata(before.attributes,after.attributes);
  }
  sameObservationMetadata(before,after){
    if(before===after)return true;
    if(!before||!after)return false;
    const keys=Object.keys(before);
    if(keys.length!==Object.keys(after).length)return false;
    return keys.every(key=>{
      if(!Object.prototype.hasOwnProperty.call(after,key))return false;
      if(["observed_at","packet_at","Last Updated"].includes(key)&&typeof before[key]==="string"&&typeof after[key]==="string")return true;
      return before[key]===after[key]||JSON.stringify(before[key])===JSON.stringify(after[key]);
    });
  }
  async loadBrand(){
    const hass=this._hass;
    if(!hass)return;
    const dark=Boolean(hass.themes?.darkMode);
    if(this.brandTheme===dark)return;
    this.brandTheme=dark;
    try{
      const {token}=await hass.callWS({type:"brands/access_token"});
      if(!token)return;
      const response=await fetch("/api/brands/integration/deltasol/"+(dark?"dark_":"")+"icon.png?token="+encodeURIComponent(token));
      if(!response.ok)return;
      const image=await response.blob();
      if(!this.isConnected||this.brandTheme!==dark)return;
      if(this.brandUrl)URL.revokeObjectURL(this.brandUrl);
      this.brandUrl=URL.createObjectURL(image);
      if(!this.editor&&this.loaded)this.scheduleRender();
    }catch{/* RESOL text remains visible when HA brand service is unavailable. */}
  }
  async loadNativeLabels(){
    const hass=this._hass;
    if(!hass?.loadBackendTranslation||this.nativeLabelsLanguage===hass.language)return;
    const language=hass.language;
    this.nativeLabelsLanguage=language;
    this.nativeLocalize=null;
    try{
      const localize=await hass.loadBackendTranslation("entity",["deltasol"]);
      if(this.nativeLabelsLanguage!==language)return;
      this.nativeLocalize=localize;
      if(this.isConnected&&!this.editor&&this.loaded)this.scheduleRender();
    }catch{/* The registry name remains the fallback. */}
  }
  language(){const code=(this._hass?.language||"en").slice(0,2);return TEXT[code]?code:"en";}
  t(key){return TEXT[this.language()][key]??TEXT.en[key]??key;}
  formatNumber(value){return new Intl.NumberFormat(this.language(),{maximumFractionDigits:6,useGrouping:false}).format(value);}

  get pending(){return Boolean(this.actions?.get(this.context)?.pending);}
  feedback(){
    const action=this.actions?.get(this.context);
    if(!action||!this.row(action.id))return this.notice||"";
    if(action.pending)return action.label+": "+this.t("working")+(action.requested?" · "+action.requested:"");
    if(this.notice&&this.notice!==action.message)return this.notice;
    return action.message?action.label+": "+action.message:"";
  }
  beginAction(row,value=null){
    if(!this.allowed(row))return null;
    const context=this.context;
    const requested=value==null?"":typeof value==="boolean"?this.optionLabel(value?"On":"Off"):typeof value==="number"?this.formatNumber(value):this.optionLabel(value);
    const action={context,id:row.entity_id,label:this.capabilityLabel(row),requested,pending:true,message:""};
    this.actions.set(context,action);this.notice="";this.render();
    return action;
  }
  finishAction(action,message){
    if(this.actions.get(action.context)!==action)return;
    action.pending=false;action.message=message;
    if(this.context===action.context){this.notice=this.row(action.id)?message:"";this.render();}
  }
  current(){return this.installations.find(item=>item.id===this.context);}
  rows(){return this.current()?.objects.flatMap(asset=>asset.capabilities)||[];}
  row(id){
    for(const asset of this.current()?.objects||[]){
      const row=asset.capabilities.find(item=>item.entity_id===id);
      if(row)return row;
    }
  }
  async load(){
    if(!this._hass||this.loading||this._hass.connected===false)return;
    this.loading=true;
    const request={connection:this._hass.connection,user:this._hass.user?.id,revision:this.projectionRevision||0};
    this.listRequest=request;
    const active=()=>this.listRequest===request&&request.connection===this._hass?.connection&&request.user===this._hass?.user?.id&&request.revision===(this.projectionRevision||0);
    try{
      const installations=await this._hass.callWS({type:"deltasol/dashboard/list"});
      if(active()){
        if(this.projectionSubscription)this.projectionSubscription.ready=false;
        this.applyProjection(installations);
      }
    }catch(error){
      if(active()){
        if(this.projectionSubscription)this.projectionSubscription.ready=false;
        if(["not_allowed","unauthorized","forbidden"].includes(error?.code))this.applyProjection([]);
        this.projectionUnavailable=true;this.editor=null;this.engineeringRequest=null;this.backupRequest=null;this.registryCleanup=null;this.render();
      }
    }finally{if(this.listRequest===request){this.loading=false;this.listRequest=null;}}
  }
  applyProjectionPatch(update){
    if(!Array.isArray(update?.patch))return false;
    const installations=this.installations.slice();
    const indexBy=(items,key)=>{
      const index=new Map();
      for(let i=0;i<items.length;i++){
        const id=items[i][key];
        if(index.has(id))return null;
        index.set(id,i);
      }
      return index;
    };
    const installationIndex=indexBy(installations,"id");
    if(!installationIndex)return false;
    let valueOnly=true;
    for(const patch of update.patch){
      const index=installationIndex.get(patch.id);
      if(index===undefined||!patch.fields||!Array.isArray(patch.objects)||!Array.isArray(patch.rows))return false;
      const before=installations[index],objects=before.objects.slice(),objectIndex=indexBy(objects,"id");
      if(!objectIndex)return false;
      const current=patch.id===this.context;
      if(current&&(Object.keys(patch.fields).length||patch.objects.length))valueOnly=false;
      // The server sends full snapshots for installation/object identity changes.
      for(const asset of patch.objects){
        const offset=objectIndex.get(asset.id);
        if(offset===undefined)return false;
        objects[offset]=asset;
      }
      for(const item of patch.rows){
        const offset=objectIndex.get(item.id);
        if(offset===undefined||!Array.isArray(item.capabilities))return false;
        const asset=objects[offset],rows=asset.capabilities.slice(),rowIndex=indexBy(rows,"entity_id");
        if(!rowIndex)return false;
        for(const row of item.capabilities){
          const at=rowIndex.get(row.entity_id);
          if(at===undefined)return false;
          if(current&&!this.projectionObservationOnly(rows[at],row))valueOnly=false;
          rows[at]=row;
        }
        objects[offset]={...asset,capabilities:rows};
      }
      if(patch.fields.name!==undefined&&patch.fields.name!==before.name)valueOnly=false;
      installations[index]={...before,...patch.fields,objects};
    }
    if(valueOnly&&this.loaded&&!this.projectionUnavailable
      &&this.renderedView===this.renderViewKey()){
      this.installations=installations;this.updateObservationLabels();
    }else this.applyProjection(installations);
    return true;
  }
  projectionObservationOnly(before,after){
    // Exact equality except numeric observation value/time. A source change,
    // permission change, stale control or different metadata takes full path.
    const {last_observed_value:oldValue,last_observed_at:oldStamp,...old}=before;
    const {last_observed_value:newValue,last_observed_at:newStamp,...next}=after;
    return this.numericObservationRow(after)&&this.valid(after)
      &&typeof oldValue==="number"&&Number.isFinite(oldValue)
      &&typeof newValue==="number"&&Number.isFinite(newValue)
      &&JSON.stringify(old)===JSON.stringify(next);
  }
  projectionScopeChanged(before,current){
    if(before===current)return false;
    const previous=before?.objects||[],next=current?.objects||[];
    if(previous===next)return false;
    if(previous.length!==next.length)return true;
    const byId=new Map(previous.map(asset=>[asset.id,asset]));
    // Invalid duplicate identifiers must not be interpreted as unchanged scope.
    if(byId.size!==previous.length)return true;
    for(const asset of next){
      const old=byId.get(asset.id);
      if(!old)return true;
      byId.delete(asset.id);
      if(old===asset||old.capabilities===asset.capabilities)continue;
      if(old.capabilities.length!==asset.capabilities.length)return true;
      for(let i=0;i<asset.capabilities.length;i++){
        const a=old.capabilities[i],b=asset.capabilities[i];
        if(a!==b&&(a.entity_id!==b.entity_id||a.depth!==b.depth||a.control!==b.control||a.return_auto_only!==b.return_auto_only))return true;
      }
    }
    return byId.size!==0;
  }
  applyProjection(installations){
    const before=this.current(),oldContext=this.context,wasUnavailable=this.projectionUnavailable;
    this.projectionUnavailable=false;
    this.installations=installations;
    if(!this.current()){this.context=installations[0]?.id||"";this.object="";}
    const current=this.current(),action=this.actions?.get(this.context);
    if(oldContext!==this.context||action&&!this.row(action.id))this.notice="";
    const scopeChanged=oldContext!==this.context||before?.engineering!==current?.engineering||before?.settings!==current?.settings||this.projectionScopeChanged(before,current);
    if(oldContext!==this.context||!current?.engineering){this.report=null;this.engineeringRequest=null;this.backupRequest=null;this.registryCleanup=null;this.query="";this.filter="all";this.page=0;if(!current?.engineering)this.protocolTests?.delete(this.context);}
    if(!this.tabs().includes(this.tab))this.tab="overview";
    if(this.object&&!this.objectsForTab().some(asset=>asset.id===this.object))this.object="";
    if(this.editor&&(oldContext!==this.context||!this.row(this.editor.id)?.control))this.editor=null;
    let reviewChanged=false;
    if(this.editor?.review){
      const row=this.row(this.editor.id),review=this.editor.review;
      if((row.reference_token&&row.reference_token!==review.reference_token)||this.state(row)?.state!==review.expected){
        this.editor.review=null;reviewChanged=true;
      }
    }
    this.loaded=true;
    if(scopeChanged||reviewChanged||wasUnavailable||this.shadowRoot?.activeElement?.dataset?.input)this.render();
    else if(!this.editingNativeValue())this.scheduleRender();
    else this.updateObservationLabels();
    if(this.tab==="diagnostics"&&current?.engineering&&!this.protocolState().checked&&!this.protocolState().checking)this.protocolRefresh(true);
  }
  tabs(){
    const installation=this.current();
    return SECTIONS.filter(tab=>tab==="settings"?Boolean(installation?.settings):tab==="engineering"?Boolean(installation?.engineering):tab==="diagnostics"?this.rows().some(row=>row.depth==="diagnostics"):true);
  }
  objectsForTab(tab=this.tab){
    const objects=this.current()?.objects||[];
    return tab==="engineering"||tab==="overview"||tab==="devices"?objects:[];
  }
  selectTab(tab){
    if(!this.tabs().includes(tab))return;
    if(this.tab!==tab)this.object="";
    this.tab=tab;
    if(tab!=="engineering"){this.engineeringRequest=null;this.backupRequest=null;this.registryCleanup=null;}
    this.editor=null;this.renameObject="";this.notice="";this.page=0;
    this.render();
    if(tab==="diagnostics"&&this.current()?.engineering)this.protocolRefresh(true);
  }
  selectObject(id){
    if(id&&!this.objectsForTab().some(asset=>asset.id===id))return;
    this.object=id;this.editor=null;this.page=0;this.render();
  }
  openObject(id){
    const asset=this.current()?.objects.find(item=>item.id===id);
    if(!asset||asset.native_function?.status==="unused")return;
    this.tab="devices";this.object=id;this.editor=null;this.renameObject="";
    this.engineeringRequest=null;this.backupRequest=null;this.registryCleanup=null;this.objectQuery="";this.objectCategory="all";
    if(asset.network_status==="inactive")this.showInactive=true;
    if(asset.network_status==="unresolved")this.showUnresolved=true;
    this.render();
    const card=Array.from(this.shadowRoot.querySelectorAll("[data-device-card]")).find(node=>node.dataset.deviceCard===id);
    if(card){card.open=true;card.scrollIntoView?.({block:"nearest"});}
  }
  state(row){return this._hass?.states?.[row.entity_id];}
  capabilityLabel(row){
    if(row.renamed)return row.name;
    if(row.schedule&&row.program&&DAYS.includes(row.day))return this.t("program")+" "+row.program+" · "+this.t(row.day);
    if(row.translation_key){
      const key="component.deltasol.entity."+(row.translation_kind||row.kind)+"."+row.translation_key+".name";
      const localize=this.nativeLocalize||this._hass?.localize;
      const label=localize?.(key,row.translation_placeholders||{});
      if(label&&label!==key)return label;
      if(row.label)return row.label;
      if(row.name)return row.name;
    }
    const label=row.native_label||this.state(row)?.attributes?.friendly_name||row.name||"RESOL";
    // A native slot number in a default property label is not the current
    // per-type instance number. Within its proven function owner the
    // property can be named without repeating that allocation slot.
    if(row.function_group&&row.native_label){
      const match=label.match(/^(?:Arrangement function|Function block|Heating function|Heating circuit|Solar function|Solar store|Solar collector|HQM) \d+ (.+)$/i);
      if(match)return this.nativeLabelTranslation(match[1])||match[1];
    }
    return this.nativeLabelTranslation(label)||label;
  }
  nativeLabelTranslation(label){
    const lang=this.language(), names=LABELS[lang]||{};
    const lookup=value=>{
      const lower=value.toLowerCase(),numbers=value.match(/\d+/g)||[];
      const translated=names[lower]??names[lower.replace(/\d+/g,"#")];
      return translated?.replace(/#/g,()=>numbers.shift());
    };
    const match=label.match(/^(Heating circuit|Function block|Arrangement function|Solar store|Solar collector|Heating function|Solar function|Solar exchanger|Solar bypass|Solar tube collector|Heating demand|Heating pump|Heating valve|HQM|Relay|Analog output|Holiday store) (\d+) (.+)$/i);
    if(match){
      const type={"heating circuit":"circuit","function block":"function","arrangement function":"function","solar store":"store","solar collector":"collector","heating function":"heating_function"}[match[1].toLowerCase()];
      const suffix=match[3],room=suffix.match(/^thermostat (\d+) (room setpoint|room hysteresis|room setback)$/i);
      const prefix=type?this.t(type):lookup(match[1]);
      const localized=room?(lookup("room thermostat")||"Room thermostat")+" "+room[1]+" · "+(lookup(room[2])||room[2]):lookup(suffix);
      if(lang!=="en"&&(!prefix||!localized))return null;
      return (prefix||match[1])+" "+match[2]+" · "+(localized||suffix);
    }
    const solar=label.match(/^(Solar holiday|Solar standby) (store cooling differential|store cooling|collector cooling limit|cooling priority)(?: (\d+))?$/i);
    if(solar){
      const prefix=lookup(solar[1]),suffix=lookup(solar[2]);
      if(lang!=="en"&&(!prefix||!suffix))return null;
      return (prefix||solar[1])+" · "+(suffix||solar[2])+(solar[3]?" "+solar[3]:"");
    }
    return lookup(label)??(lang==="en"?label:null);
  }
  weeklyOwnerLabel(label){
    const lang=this.language(),names=LABELS[lang]||{};
    const match=label.match(/^(Arrangement function|Heating function|Heating circuit) (\d+)(?: \/ Room thermostat (\d+))?$/);
    if(!match)return names[label.toLowerCase()]||label;
    const type={"Arrangement function":"function","Heating function":"heating_function","Heating circuit":"circuit"}[match[1]];
    return this.t(type)+" "+match[2]+(match[3]?" / "+(names["room thermostat"]||"Room thermostat")+" "+match[3]:"");
  }
  optionLabel(value){
    return this.optionTranslation(value)??value;
  }
  optionTranslation(value){
    return this.language()==="en"?value:MODE_LABELS[this.language()]?.[value];
  }
  value(row,technical=false){
    const state=this.state(row);
    if(row.return_auto_only&&state?.state==="unknown"&&row.last_observed_value!=null)return this.optionLabel(row.last_observed_value);
    if(!this.valid(row)){
      const status=this.status(row);
      return this.t(["inactive","module_not_observed","input_unconfirmed","previously_observed_unavailable"].includes(status)?status:state?.state==="unknown"?"unknown":"unavailable");
    }
    const unit=state.attributes.unit_of_measurement;
    const numeric=unit&&String(state.state).trim()!==""&&Number.isFinite(Number(state.state));
    const displayed=(row.kind==="binary_sensor"&&["on","off"].includes(state.state)?this.t(state.state):row.kind==="select"||row.kind==="switch"?this.optionLabel(row.kind==="switch"?(state.state==="on"?"On":"Off"):state.state):numeric?this.formatNumber(Number(state.state)):state.state)+(unit?" "+unit:"");
    const freshness=state.attributes.freshness;
    return technical&&row.kind==="sensor"&&["stale_last_known","cached"].includes(freshness)?displayed+" · "+this.t("last_known"):displayed;
  }
  valid(row){return this.status(row)==="available";}
  status(row){
    const state=this.state(row);
    if(state?.state==="unknown")return row.kind==="sensor"?(state.attributes?.["Measurement status"]||"unknown"):"unknown";
    if(state&&state.state!=="unavailable"){
      const reason=row.kind==="sensor"?state.attributes?.["Measurement status"]:null;
      // Preserve the accepted native value through normal renewal gaps.
      // An actual fault or lost source is not a normal measurement.
      if(["sensor_fault","telemetry_unavailable","previously_observed_unavailable","module_not_observed","unit_mismatch","field_missing","equivalent_source_unavailable","input_unconfirmed"].includes(reason))return reason;
      return "available";
    }
    const reason=state?.attributes?.["Measurement status"]||state?.attributes?.observation_quality||row.availability;
    return reason&&!["available","unknown"].includes(reason)?reason:"unavailable";
  }
  canControl(row){const state=this.state(row);return Boolean(!this.projectionUnavailable&&this._hass?.connected!==false&&row?.control&&state&&state.state!=="unavailable");}
  allowed(row){return this.canControl(row)&&!this.pending;}
  actionHint(row){
    const recovery=this.state(row)?.attributes?.relay_recovery;
    return recovery?'<small>'+escape(this.t(recovery.outcome)+" · "+this.optionLabel(recovery.mode))+'</small>':"";
  }
  control(row,buttonLabel="apply"){
    const id=escape(row.entity_id), state=this.state(row), attrs=state?.attributes||{},disabled=this.allowed(row)?"":"disabled";
    if(!row.control)return "";
    if(row.return_auto_only)return '<button data-action="'+id+'" data-value="&quot;Auto&quot;" '+disabled+'>'+escape(this.t("return_auto"))+'</button>';
    if(row.schedule)return '<button data-edit="'+id+'" '+disabled+'>'+escape(this.t("preview"))+'</button>';
    if(row.kind==="switch"){const values=this.valid(row)?[state.state!=="on"]:[true,false];return values.map(value=>'<button data-action="'+id+'" data-value="'+value+'" '+disabled+'>'+escape(this.t(value?"on":"off"))+'</button>').join("");}
    if(row.kind==="button")return '<button data-action="'+id+'" data-value="null" '+disabled+'>'+escape(this.t(buttonLabel))+'</button>';
    if(row.kind==="select")return '<select aria-label="'+escape(this.capabilityLabel(row))+'" data-input="'+id+'" '+disabled+'>'+ (!this.valid(row)?'<option value="" selected disabled>'+escape(this.t("not_confirmed"))+'</option>':"")+(attrs.options||[]).map(v=>'<option value="'+escape(v)+'" '+(state?.state===v?"selected":"")+'>'+escape(this.optionLabel(v))+'</option>').join("")+'</select><button data-apply="'+id+'" '+disabled+'>'+escape(this.t("apply"))+'</button>'+(row.role==="relay_mode"&&state?.state!=="Auto"&&attrs.options?.includes("Auto")?'<button data-action="'+id+'" data-value="&quot;Auto&quot;" '+disabled+'>'+escape(this.t("return_auto"))+'</button>':"");
    if(row.kind==="number"||row.kind==="text"){
      const type=row.kind==="number"?"number":"text";
      const limits=type==="number"?["min","max","step"].map(k=>attrs[k]===undefined?"":" "+k+'="'+escape(attrs[k])+'"').join(""):"";
      return '<input aria-label="'+escape(this.capabilityLabel(row))+'" data-input="'+id+'" type="'+type+'" value="'+escape(this.valid(row)?state?.state||"":"")+'" '+limits+' '+disabled+'><button data-apply="'+id+'" '+disabled+'>'+escape(this.t("apply"))+'</button>';
    }
    return "";
  }
  entityLink(row,body="",label=this.capabilityLabel(row)){
    return '<button class="inspect" title="'+escape(this.t("inspect")+": "+row.entity_id)+'" aria-label="'+escape(this.t("inspect")+": "+label)+'" data-inspect="'+escape(row.entity_id)+'">'+escape(label)+body+'</button>';
  }
  hardwareDiscoveryDetails(row,hardware){
    // Native HA attributes are the only source of these discovery facts.
    const line=(label,raw)=>'<div class="line"><span>'+escape(this.t(label))+'</span><strong>'+escape(raw==null?this.t("not_confirmed"):typeof raw==="number"?this.formatNumber(raw):this.t(String(raw)))+'</strong></div>';
    const fields=(value,labels)=>Object.entries(labels).map(([key,label])=>line(label,value[key])).join("");
    const inventory=(value)=>Object.entries(value||{}).map(([key,status])=>line(key,status)).join("");
    let content=fields(hardware,{status:"Discovery status",profile:"Controller profile",profile_status:"Layout status",channel:"Bus channel",address:"Source address",changeset:"Changeset",observed_at:"Last observation"});
    if(hardware.structural_reconciliation)content+=fields(hardware.structural_reconciliation,{last_reconciled_at:"Last structural reconciliation",historical_roles:"Retained hardware observations",pending_rotation:"Inventory pending"});
    if(hardware.protocol_capability)content+='<h3>'+escape(this.t("Controller protocol capability"))+'</h3>'+fields(hardware.protocol_capability,{parameter_protocol:"Parameter protocol",status:"Capability evidence",flags:"Advertised flags",bulk_transactions_advertised:"Bulk transactions advertised",observed_at:"Last observation"});
    if(hardware.hardware_coverage){
      const coverage=hardware.hardware_coverage;
      content+='<h3>'+escape(this.t("Hardware inventory coverage"))+'</h3>'+line("Observation status",coverage.status);
      const scopes=[[coverage,null],[coverage.without_physical_mapping,"registry_without_physical_mapping"]];
      for(const [scope,label] of scopes){
        if(!scope)continue;
        if(label)content+='<h4>'+escape(this.t(label))+'</h4>';
        for(const registry of ["modules","outputs","inputs"]){
        const record=scope[registry];
        if(!record)continue;
        content+='<h4>'+escape(this.t(registry))+'</h4>'+fields(record,{expected:"Expected",attempted:"Attempted",read:"read",unresolved:"Unresolved",pending:"Pending"});
        if(registry==="inputs")content+=fields(record,{definitions_expected:"Expected definitions",definitions_verified:"Verified definitions",read_candidates_verified:"Verified read candidates"});
        }
      }
    }
    if(Object.keys(hardware.module_registry||{}).length){
      content+='<h3>'+escape(this.t("Native module registry"))+'</h3>';
      for(const [slot,record] of Object.entries(hardware.module_registry)){
        content+='<h4>'+escape(slot)+'</h4>'+fields(record,{physical_address:"Mapped physical address",source_status:"Physical source",observed_at:"Last observation"})+Object.entries(record.flags||{}).map(([name,flag])=>line(name+" / "+flag.index,this.t(String(flag.status??"not_confirmed"))+" · "+String(flag.value??this.t("not_confirmed")))).join("");
      }
    }
    if(Object.keys(hardware.output_registry||{}).length){
      const outputGroups={};
      for(const [slot,record] of Object.entries(hardware.output_registry)){
        (outputGroups[slot.split("/")[0]]??=[]).push([slot,record]);
      }
      content+='<h3>'+escape(this.t("Native output registry"))+'</h3>';
      for(const [group,slots] of Object.entries(outputGroups)){
        const read=slots.filter(([,record])=>record.status==="read").length;
        content+='<details data-disclosure="'+escape(JSON.stringify(["native-output-registry",row.entity_id,group]))+'"><summary>'+escape(group+" · "+read+"/"+slots.length+" "+this.t("read"))+'</summary>'+slots.map(([slot,record])=>'<h4>'+escape(slot)+'</h4>'+fields(record,{parameter:"Native parameter",index:"Reference index",status:"Observation status",raw_role:"Raw role",assignment_status:"Assignment status",role:"Role",instance:"Instance",physical_address:"Mapped physical address",physical_port:"Mapped physical port",source_status:"Physical source",observed_at:"Last observation"})).join("")+'</details>';
      }
    }
    if(hardware.input_catalog_status){
      content+='<h3>'+escape(this.t("Native input registry"))+'</h3>'+line("Catalogue status",hardware.input_catalog_status);
      const groups={};
      for(const [slot,record] of Object.entries(hardware.input_registry||{})){
        (groups[slot.split("/")[0]]??=[]).push([slot,record]);
      }
      for(const [group,slots] of Object.entries(groups)){
        content+='<details data-disclosure="'+escape(JSON.stringify(["native-input-registry",row.entity_id,group]))+'"><summary>'+escape(group+" · "+slots.length)+'</summary>'+slots.map(([slot,record])=>'<h4>'+escape(slot)+'</h4>'+fields(record,{physical_port:"Mapped physical port",source_status:"Physical source"})+Object.entries(record.definitions||{}).map(([name,value])=>line(name,value.status)+fields(value,{index:"Reference index",type:"Native type",raw_value:"Raw value",configured_type:"Configured type",type_status:"Type status",decoded_value:"Decoded value",availability_status:"Native possibility",switch_state_status:"Switch state status",switch_state_raw:"Current switch state (raw)",switch_state:"Switch state",evidence:"Evidence",observed_at:"Last observation"})).join("")).join("")+'</details>';
      }
    }
    for(const [name,group] of Object.entries(hardware.groups||{})){
      content+='<h3>'+escape(name+" / "+group.address)+'</h3>'+fields(group,{source_status:"Source presence",registration_status:"Registration status",relay_slots:"Relay slots"});
      if(group.port_evidence){
        content+=fields(group.port_evidence,{profile_declared:"declared_ports",reported_outside_profile:"outside_profile_ports",current_io_properties:"current_io_properties",cached_io_properties:"cached_io_properties"});
        content+=inventory(group.port_evidence.observation_status);
      }
      if(group.registry_coverage){
        content+='<h4>'+escape(this.t("Hardware inventory coverage"))+'</h4>';
        for(const registry of ["modules","outputs","inputs"]){
          const record=group.registry_coverage[registry];
          if(!record)continue;
          content+='<div class="muted">'+escape(this.t(registry))+'</div>'+fields(record,{expected:"Expected",attempted:"Attempted",read:"read",unresolved:"Unresolved",pending:"Pending"});
          if(registry==="inputs")content+=fields(record,{definitions_expected:"Expected definitions",definitions_verified:"Verified definitions",read_candidates_verified:"Verified read candidates"});
        }
      }
      if(Object.keys(group.profile_port_limits||{}).length)content+='<h4>'+escape(this.t("Profile port limits"))+'</h4>'+inventory(group.profile_port_limits);
      if(Object.keys(group.ports||{}).length)content+='<h4>'+escape(this.t("Hardware ports"))+'</h4>'+Object.entries(group.ports).map(([name,port])=>line(name,port.observation_status)+line("Declared kind",port.declared_kind)+inventory(port.properties)+(port.native_input_slots?.length?line("Native input registry",port.native_input_slots.join(", ")):port.native_input_slot?line("Native input registry",port.native_input_slot):"")+(port.native_output_slot?line("Native output registry",port.native_output_slot):"")+(port.relay_configuration?fields(port.relay_configuration,{status:"Relay configuration",observed_at:"Last observation",speed_control:"Speed control",registration_source:"Registration source"}):"")).join("");
      if(group.virtual_port_inventory)content+=line("Virtual port inventory",group.virtual_port_inventory);
      if(Object.keys(group.registration_evidence||{}).length)content+='<h4>'+escape(this.t("Registration evidence"))+'</h4>'+Object.entries(group.registration_evidence).map(([key,evidence])=>'<div class="line"><span>'+escape(key+" / "+(evidence.index??this.t("not_confirmed")))+'</span><strong>'+escape(this.t(String(evidence.status??"not_confirmed"))+" · "+String(evidence.value??this.t("not_confirmed")))+'</strong></div>').join("");
    }
    return content;
  }
  detail(row,control,label=this.capabilityLabel(row),technical=this.tab==="engineering"){
    const state=this.state(row),status=this.status(row),attrs=state?.attributes||{};
    const historical=technical&&!this.valid(row)&&row.last_observed_at&&row.last_observed_value!=null&&!(row.return_auto_only&&state?.state==="unknown");
    const previous=historical?(typeof row.last_observed_value==="number"?this.formatNumber(row.last_observed_value):row.kind==="switch"?this.optionLabel(row.last_observed_value?"On":"Off"):this.optionLabel(row.last_observed_value))+(row.last_observed_unit?" "+row.last_observed_unit:""):"";
    const nativeReason=attrs["Measurement status"];
    const fault=nativeReason==="sensor_fault"||status==="sensor_fault"||(status==="requirements_not_confirmed"&&!row.verification_pending);
    const reason=fault?this.t(nativeReason||status):technical&&status!=="available"?this.t(nativeReason||status):"";
    // The stable observation binding includes unavailable and recovered values.
    const observationValue=["sensor","binary_sensor"].includes(row.kind)&&row.depth==="status"&&!row.control?' data-observation-value="'+escape(row.entity_id)+'"'+(technical?' data-technical-value="true"':""):"";
    const evidence=technical?'<details data-disclosure="'+escape(JSON.stringify(["source",row.entity_id]))+'"><summary>'+escape(this.t("source"))+'</summary><pre>'+escape(JSON.stringify({entity_id:row.entity_id,parameter:row.parameter,index:row.reference_index,source_address:row.source_address,controller_address:row.controller_address,references:row.live_reference_context,telemetry_packet:row.telemetry_packet,telemetry_field:row.telemetry_field,telemetry_source:row.telemetry_source,telemetry_parameter_mapping:row.telemetry_parameter_mapping,property_identity:attrs.property_identity,capability_identity:attrs.capability_identity,freshness:attrs.freshness,availability:status},null,2))+'</pre></details>':"";
    return '<div class="line entity-row"><div class="grow">'+this.entityLink(row,'<span class="value"'+observationValue+'>'+escape(this.value(row,technical))+'</span>',label)+(historical?'<small>'+escape(this.t("last_known")+": "+previous)+'</small>':"")+(reason?'<small class="'+(fault?"warning":"muted")+'">'+escape(reason)+'</small>':"")+(technical?'<small data-observed="'+escape(row.entity_id)+'" hidden></small>':"")+this.actionHint(row)+evidence+(technical&&attrs.hardware_discovery?this.hardwareDiscoveryDetails(row,attrs.hardware_discovery):"")+'</div><div class="actions">'+(control?this.control(row):"")+'</div></div>';
  }
  visibleRows(asset,tab=this.tab){
    if(tab==="diagnostics")return asset.capabilities.filter(row=>row.depth==="diagnostics");
    const rows=asset.capabilities.filter(row=>row.depth!=="diagnostics");
    if(tab==="engineering")return this.object?rows:rows.filter(row=>row.depth==="engineering"||["input_unconfirmed","module_not_observed","previously_observed_unavailable"].includes(this.status(row)));
    return rows.filter(row=>row.depth!=="engineering"&&(this.object===asset.id||this.status(row)!=="module_not_observed"&&(this.status(row)!=="input_unconfirmed"||row.renamed)));
  }
  objectTitle(asset){
    if(asset.native_function&&!asset.renamed)return this.nativeTitle(asset);
    return asset.name||this.nativeTitle(asset);
  }
  nativeTitle(asset){
    const native=asset.native_function;
    if(native){
      const identity=native.type?native:native.retained_identity;
      if(identity?.type){
        const label=NATIVE_FUNCTION_TYPES[this.language()]?.[identity.type]||NATIVE_FUNCTION_TYPES.en[identity.type]||this.t(identity.type);
        return label+" "+(identity.number??(identity.type==="Frei"?native.slot:this.t("native_slot")+" "+native.slot))+(identity!==native?" · "+this.t("last_known"):"");
      }
      return this.t("native_type")+" · "+this.t("not_confirmed")+" ("+this.t("native_slot")+" "+native.slot+")";
    }
    if(asset.object_kind)return this.t(asset.object_kind)+(asset.object_number!=null?" "+asset.object_number:"");
    return asset.native_name||asset.name||"RESOL";
  }
  category(asset){return asset.category||(asset.object_kind?"logical":"physical");}
  networkStatus(asset){return ["active","configured","inactive","unresolved","unavailable"].includes(asset.network_status)?asset.network_status:"unresolved";}
  ownerAccent(asset){
    const id=asset.physical_owner||(this.category(asset)==="logical"?"":asset.id);
    if(!id)return "var(--secondary-text-color)";
    const palette=["#008568","#697bc6","#177fbd","#9b5b95","#8b7145","#476d88"];
    let hash=0;for(const char of id)hash=(Math.imul(hash,31)+char.charCodeAt(0))>>>0;
    return palette[hash%palette.length];
  }
  assetStatusLabel(asset){
    const status=this.networkStatus(asset),native=asset.native_function;
    if(native?.status==="configured"){
      const configured=this.t(["enabled","switch_controlled","disabled"].includes(native.activity_mode)?"configured_"+native.activity_mode:"activation_not_confirmed");
      return configured+(status==="unavailable"?" · "+this.t("unavailable"):"");
    }
    if(status==="configured"||this.category(asset)==="logical"&&status==="active")return this.t("configured_status");
    return this.t(status==="unavailable"?status:"network_"+status);
  }
  statusDot(status,text=null){
    const label=escape(text||this.t(status==="configured"?"configured_status":status==="unavailable"?status:"network_"+status));
    return '<span class="status-dot" data-status="'+escape(status)+'" role="img" aria-label="'+label+'" title="'+label+'"></span>';
  }
  identityIcon(asset){
    const category=this.category(asset),native=asset.native_function;
    if(category==="gateway")return "mdi:lan-connect";
    if(category==="physical")return "mdi:chip";
    if(category==="source")return "mdi:database-outline";
    if(native?.status!=="configured"||native.identity_conflict)return "mdi:shape-outline";
    if(native.type==="Feststoffkessel")return "mdi:fire";
    if(native.type==="Parallelrelais")return "mdi:source-branch";
    if(native.type==="Funktionsblock")return "mdi:shape";
    return {heat_meter:"mdi:gauge",solar_collector:"mdi:solar-power",solar_store:"mdi:water-boiler",heating_circuit:"mdi:radiator",weekly:"mdi:calendar-clock"}[native.family]||"mdi:shape-outline";
  }
  identity(asset){
    const owner=this.current()?.objects.find(item=>item.id===asset.physical_owner);
    const type=this.nativeTitle(asset),name=this.objectTitle(asset);
    const ownerLabel=this.category(asset)==="logical"?'<span class="identity-owner">'+escape(this.t("physical_owner")+": "+(owner?this.nativeTitle(owner)+" · "+this.objectTitle(owner):this.t("owner_unknown")))+'</span>':"";
    const status=this.networkStatus(asset),label=this.assetStatusLabel(asset);
    const logical=this.category(asset)==="logical";
    const dot=logical&&status==="active"?"configured":status;
    const operationRow=logical?this.readOnlyRows(asset).find(([,item])=>item.label==="runtime_status"&&item.quality==="read"&&item.applicability==="applicable"&&item.observed_at&&RUNTIME_STATUS_COPY.en["runtime_"+item.value]):null;
    const operation=logical&&asset.native_function?.status==="configured"&&asset.native_function.family!=="weekly"?" · "+(operationRow?this.t("runtime_"+operationRow[1].value):this.t("operation_not_confirmed")):"";
    return '<span class="identity"><ha-icon class="identity-icon" icon="'+escape(this.identityIcon(asset))+'" aria-hidden="true"></ha-icon><span class="identity-copy"><span class="identity-type">'+escape(type)+'</span>'+(asset.native_serial?'<span class="identity-serial">'+escape(this.t("serial_number")+": "+asset.native_serial)+'</span>':"")+(name!==type?'<span class="identity-name">'+escape(name)+'</span>':"")+ownerLabel+'<span class="identity-status">'+escape(label+operation)+'</span></span>'+this.statusDot(dot,label)+'</span>';
  }
  visibleObject(asset){
    if(asset.native_function?.status==="unused")return false;
    const status=this.networkStatus(asset);
    return (status!=="inactive"||this.showInactive)&&(status!=="unresolved"||this.showUnresolved!==false);
  }
  visibilityFilters(){
    return '<div class="toolbar visibility-filters"><label><input id="show-inactive" type="checkbox" '+(this.showInactive?"checked":"")+'>'+escape(this.t("show_inactive"))+'</label><label><input id="show-unresolved" type="checkbox" '+(this.showUnresolved!==false?"checked":"")+'>'+escape(this.t("show_unresolved"))+'</label></div>';
  }
  relatedObjects(id){
    const objects=this.current()?.objects||[],selected=objects.find(asset=>asset.id===id);
    const related=new Set(id?[id]:[]);
    if(!selected)return related;
    if(selected.physical_owner)related.add(selected.physical_owner);
    for(const relation of this.operationalRelations(selected))if(relation.resolution==="linked"){
      if(relation.source_object)related.add(relation.source_object);
      for(const source of relation.source_objects||[])related.add(source);
    }
    for(const asset of objects){
      if(asset.physical_owner===id||this.operationalRelations(asset).some(rel=>rel.resolution==="linked"&&(rel.source_object===id||(rel.source_objects||[]).includes(id))))related.add(asset.id);
    }
    return related;
  }
  networkCard(asset,related){
    const id=escape(asset.id);
    return '<article class="network-card'+(related.has(asset.id)?" related":"")+'" style="--owner-accent:'+this.ownerAccent(asset)+'"><button class="network-select" data-network-object="'+id+'" aria-pressed="'+(this.networkSelection===asset.id)+'">'+this.identity(asset)+'</button><button class="network-open" data-open-object="'+id+'" aria-label="'+escape(this.t("details")+": "+this.objectTitle(asset))+'" title="'+escape(this.t("details"))+'">›</button></article>';
  }
  overviewView(){
    const objects=(this.current()?.objects||[]).filter(asset=>this.visibleObject(asset));
    const related=this.relatedObjects(this.networkSelection);
    const group=(category,label)=>'<section class="network-column"><h2>'+escape(this.t(label))+'</h2>'+objects.filter(asset=>this.category(asset)===category).map(asset=>this.networkCard(asset,related)).join("")+'</section>';
    return '<section class="network"><h1>'+escape(this.t("network"))+'</h1>'+this.visibilityFilters()+'<div class="network-gateways">'+objects.filter(asset=>this.category(asset)==="gateway").map(asset=>this.networkCard(asset,related)).join("")+'</div><svg class="network-connector" viewBox="0 0 340 30" preserveAspectRatio="none" aria-hidden="true"><path d="M170 0V15H83V30M170 15H257V30" stroke="currentColor" stroke-width="1.5" fill="none"/></svg><div class="network-columns">'+group("physical","physical_devices")+group("logical","logical_functions")+'</div><div class="network-legend">'+["active","configured","inactive","unresolved","unavailable"].map(status=>'<span>'+this.statusDot(status)+escape(this.t(status==="configured"?"configured_status":status==="unavailable"?status:"network_"+status))+'</span>').join("")+'</div></section>'+this.attentionView();
  }
  attentionItems(){
    const current=this.current(),items=[];
    if(!current)return items;
    const h=current.health;
    if(h?.telemetry===false)items.push({reason:"telemetry_unavailable",action:"connection_action",asset:null,rows:[]});
    else if(h?.parameter_access&&h.parameter_current===false&&!h.parameter_starting)items.push({reason:"parameter_unavailable",action:"parameter_action",asset:null,rows:[]});
    else if(h?.refresh_failed)items.push({reason:"refresh_incomplete",action:"parameter_action",asset:null,rows:[]});
    const delayed=[],seen=new Set();
    for(const asset of current.objects){
      if(asset.native_function?.status==="unused"||this.object&&asset.id!==this.object)continue;
      const groups=new Map();
      const attentionRows=[...new Map([...this.visibleRows(asset),...asset.capabilities.filter(row=>row.role==="relay_mode")].map(row=>[row.entity_id,row])).values()];
      for(const row of attentionRows){
        if(row.depth!=="status"&&row.depth!=="controls"&&row.role!=="configured_activity"&&row.role!=="relay_mode")continue;
        let reason;
        if(row.role==="relay_mode"&&this.valid(row)&&this.state(row)?.state!=="Auto")reason="override";
        else if(row.role==="attention"&&this.valid(row)&&this.state(row)?.state==="on")reason="alarm_action";
        else if(!this.valid(row))reason=this.status(row);
        else if(row.kind==="sensor"&&this.state(row)?.attributes?.["Measurement status"]==="sensor_fault")reason="sensor_fault";
        else continue;
        if(reason==="inactive"||reason==="monitoring_disabled"||reason==="module_not_observed"||reason==="input_unconfirmed"&&!row.renamed)continue;
        if(row.verification_pending&&["unknown","unavailable","requirements_not_confirmed","parameter_unavailable"].includes(reason))continue;
        // Linked or retained projections can repeat the same HA entity in
        // different objects. Keep distinct entities and conditions visible.
        const identity=JSON.stringify([row.entity_id,reason]);
        if(seen.has(identity))continue;
        seen.add(identity);
        if(["parameter_unavailable","telemetry_unavailable","packet_stale","field_missing","previously_observed_unavailable"].includes(reason)||(reason==="unknown"&&row.last_observed_at)){
          delayed.push(row);continue;
        }
        if(!groups.has(reason))groups.set(reason,[]);
        groups.get(reason).push(row);
      }
      for(const [reason,rows] of groups){
        const action=reason==="override"?"override_help":reason==="alarm_action"?"alarm_action":reason==="requirements_not_confirmed"?"requirements_action":reason==="telemetry_unavailable"?"connection_action":reason==="parameter_unavailable"?"parameter_action":"unknown_action";
        items.push({reason,action,asset,rows});
      }
    }
    if(delayed.length&&!items.some(item=>!item.asset&&["parameter_unavailable","refresh_incomplete","telemetry_unavailable"].includes(item.reason)))items.unshift({reason:"refresh_incomplete",action:"parameter_action",asset:null,rows:delayed});
    return items;
  }
  attentionView(){
    const items=this.attentionItems();
    if(!items.length)return "";
    return '<section class="attention-list"><h2>'+escape(this.t("attention_title"))+'</h2>'+items.map(item=>'<div class="line"><div class="grow"><strong class="warning">'+escape((item.asset?this.objectTitle(item.asset)+" · ":"")+this.t(item.reason))+'</strong>'+(item.rows.length?'<div>'+escape(([...new Set(item.rows.map(row=>this.capabilityLabel(row)))].slice(0,3).join(", ")+(item.rows.length>3?" (+"+(item.rows.length-3)+")":"")))+'</div>':"")+(item.reason==="override"?'<small>'+escape(this.t("override_help"))+'</small>':"")+'</div>'+(item.asset&&this.object!==item.asset.id?'<button data-source-object="'+escape(item.asset.id)+'">'+escape(this.t("view_object"))+'</button>':"")+'</div>').join("")+'</section>';
  }
  summary(){
    const h=this.current()?.health;
    if(!h)return "";
    if(this.tab!=="engineering"){
      const line=(label,status)=>'<div class="line"><span>'+escape(this.t(label))+'</span><strong>'+escape(this.t(status))+'</strong></div>';
      const bus=this.rows().find(row=>row.role==="vbus_communication");
      const http=this.rows().find(row=>row.role==="http_communication");
      const nativeLine=(row,label)=>'<div class="line">'+this.entityLink(row,'<span class="value">'+escape(this.t(this.state(row)?.state||"not_confirmed"))+'</span>',this.t(label))+'</div>';
      return '<section class="card" aria-label="'+escape(this.t("connection_health"))+'"><h2>'+this.pageHeading("connection_health","mdi:heart-pulse")+'</h2>'+line("dashboard_connection",this.projectionUnavailable?"dashboard_unavailable":"available")+line("gateway_telemetry",h.telemetry?"telemetry_ok":"telemetry_bad")+(http?nativeLine(http,"HTTP Communication"):"")+(bus?nativeLine(bus,"VBus Communication"):"")+line("parameter_communication",h.parameter_access?(h.parameter_current?"available":"parameter_pending"):h.generic_controller?"not_applicable":"not_confirmed")+'</section>';
    }
    const coverage=h.selector_coverage||{};
    const discovery=coverage.total?'<p>'+escape(this.t("selectors_checked"))+': '+coverage.attempted+' / '+coverage.total+'</p><progress max="'+coverage.total+'" value="'+coverage.attempted+'"></progress><p class="muted">'+escape(this.t("selectors_read"))+': '+coverage.observed+' · '+escape(this.t("selectors_unresolved"))+': '+coverage.unresolved+' · '+escape(this.t("selectors_pending"))+': '+coverage.pending+'</p>'+ (coverage.refused?'<p>'+escape(this.t("selectors_refused"))+': '+coverage.refused+'</p>':"")+(coverage.layout_mismatch?'<p class="warning">'+escape(this.t("selectors_mismatch"))+': '+coverage.layout_mismatch+'</p>':"")+(coverage.cached?'<p class="muted">'+escape(this.t("selectors_cached"))+': '+coverage.cached+'</p>':""):"";
    const statusRow=this.rows().find(row=>row.role==="configuration_discovery_status");
    const hardware=statusRow&&this.state(statusRow)?.attributes?.hardware_discovery;
    const relations=(this.current()?.objects||[]).flatMap(asset=>asset.relations||[]);
    const mappingCounts=[["linked","mapping_linked"],["unassigned","unassigned_reference"],["unresolved","network_unresolved"],["stored_reference","stored_reference"],["native_reference_only","native_reference_only"],["ambiguous","mapping_ambiguous"],["last_known","last_known"]].map(([status,label])=>[label,relations.filter(rel=>rel.resolution===status).length]).filter(([,count])=>count);
    const hardwareSummary='<div><strong>'+escape(this.t("Hardware discovery"))+'</strong><p>'+escape(this.t(hardware?.status||"not_confirmed"))+'</p>'+(hardware?.profile?'<small>'+escape([hardware.profile,hardware.address,hardware.changeset].filter(Boolean).join(" · "))+'</small>':"")+'</div>';
    const mappingSummary='<div><strong>'+escape(this.t("mapping_inventory"))+'</strong>'+ (mappingCounts.length?mappingCounts.map(([label,count])=>'<p class="muted">'+escape(this.t(label))+': '+count+'</p>').join(""):'<p class="muted">'+escape(this.t("no_mapping_evidence"))+'</p>')+'</div>';
    return '<section class="card" aria-label="'+escape(this.t("summary"))+'"><h2>'+this.pageHeading("discovery_heading","mdi:radar")+'</h2><div class="grid">'+hardwareSummary+(h.parameter_access?'<div><strong>'+escape(this.t("selectors"))+'</strong>'+discovery+((coverage.pending>0||coverage.cached>0)&&h.selector_wait_reason?'<p class="muted">'+escape(this.t(h.selector_wait_reason))+'</p>':"")+(!h.catalogue?'<p class="muted">'+escape(this.t("catalogue_pending"))+'</p>':"")+(h.parameter_current===false?'<p class="'+(h.parameter_starting?"muted":"warning")+'">'+escape(this.t("parameter_pending"))+'</p>':"")+'</div>':"")+mappingSummary+'</div>'+(h.generic_controller?'<p class="muted">'+escape(this.t("generic_controller"))+'</p>':"")+(h.checkpoint?'<p class="'+(h.checkpoint_attention===false?"muted":"warning")+'">'+escape(this.t("checkpoint"))+'</p>':"")+'</section>';
  }
  weekPrograms(assetId=this.object){
    const assets=this.current()?.objects||[];
    const selected=assets.find(asset=>asset.id===assetId);
    const linked=selected?this.operationalRelations(selected).filter(rel=>rel.kind==="weekly_reference"&&rel.resolution==="linked"&&rel.source_object):[];
    const programs=new Map();
    for(const asset of assets)for(const row of asset.capabilities){
      if(!row.schedule||!row.program||!DAYS.includes(row.day))continue;
      const key=asset.id+":"+row.program;
      if(!programs.has(key))programs.set(key,{key,owner:asset.id,physicalOwner:asset.physical_owner||(asset.category==="physical"?asset.id:null),number:row.program,days:new Map()});
      programs.get(key).days.set(row.day,row);
    }
    const all=[...programs.values()];
    const owner=selected?.physical_owner||(selected?.category==="physical"?selected.id:null);
    // Program numbers are controller-local. Without a unique verified owner
    // show the native schedule only on its own object, never guess a link.
    const scoped=all.filter(program=>owner&&program.physicalOwner===owner);
    return all.filter(program=>!assetId||program.owner===assetId||
      scoped.includes(program)&&scoped.filter(candidate=>candidate.number===program.number).length===1&&
      linked.some(rel=>rel.number===program.number&&rel.source_object===program.owner)
    ).sort((a,b)=>a.number-b.number);
  }
  weekView(editable=true,assetId=this.object,selected=null){
    const programs=this.weekPrograms(assetId);
    if(!programs.length)return "";
    const reserved=new Set(selected&&selected.id!==assetId?this.weekPrograms(selected.id).map(program=>program.key):[]);
    return '<h2 style="margin-top:24px">'+escape(this.t("schedule"))+'</h2><div class="grid">'+programs.map(program=>{
      const refs=[...new Set([...program.days.values()].flatMap(row=>row.shared_references||[]))];
      return '<section class="card"><h3>'+escape(this.t("program")+" "+program.number)+'</h3><p class="muted">'+escape(this.t("reference"))+' '+escape(refs.map(label=>this.weeklyOwnerLabel(label)).join(", ")||this.t("no_refs"))+'</p>'+DAYS.map(day=>{
        const row=program.days.get(day);
        if(!row)return '<div class="line"><span>'+escape(this.t(day))+'</span><span class="muted">'+escape(this.t("not_confirmed"))+'</span></div>';
        const value=this.state(row)?.state;
        const intervals=this.valid(row)&&value?value.split(",").map(interval=>interval.trim().split("-")):[];
        const bars=intervals.map(pair=>{
          const minutes=clock=>{const parts=clock?.split(":").map(Number)||[];return parts.length===2?parts[0]*60+parts[1]:NaN;};
          const a=minutes(pair[0]),b=minutes(pair[1]);
          return Number.isFinite(a)&&Number.isFinite(b)&&a>=0&&b<=1440&&b>a?'<span style="position:absolute;left:'+(a/14.4)+'%;width:'+((b-a)/14.4)+'%;height:100%;background:var(--primary-color)"></span>':"";
        }).join("");
        const label=this.t(day),summary=this.valid(row)?value||this.t("no_intervals"):this.t("not_confirmed");
        return '<div class="line"><div class="grow">'+this.entityLink(row,'<span class="value">'+escape(summary)+'</span>',label)+'<div aria-hidden="true" style="height:10px;position:relative;border-radius:4px;overflow:hidden;background:var(--divider-color);margin:8px 0">'+bars+'</div></div>'+(editable&&!reserved.has(program.key)?this.control(row):"")+'</div>';
      }).join("")+'</section>';
    }).join("")+'</div>';
  }
  linkedMeasurement(rel){
    if(rel.kind!=="sensor_reference"||rel.resolution!=="linked"||!rel.source_entity)return null;
    const source=this.current()?.objects.find(item=>item.id===rel.source_object);
    return source?.capabilities.find(row=>row.entity_id===rel.source_entity)||null;
  }
  relationView(asset,relations=asset.relations||[],wrapped=true,includeReadback=true,outputEditable=true,displayed=new Set(asset.capabilities.map(row=>row.entity_id))){
    if(!relations.length)return "";
    const content=relations.map(rel=>{
      const source=rel.resolution==="linked"?this.current()?.objects.find(item=>item.id===rel.source_object):null;
      const targets=rel.resolution==="linked"?(rel.source_objects||[]).map(id=>this.current()?.objects.find(item=>item.id===id)).filter(Boolean):[];
      const exactOutput=includeReadback&&source&&rel.kind!=="sensor_reference"&&rel.source_entity?source.capabilities.find(row=>row.entity_id===rel.source_entity):null;
      const number=rel.source_output_number??(exactOutput?.role==="actual_speed"?exactOutput.output_number:null);
      const linked=includeReadback&&source&&rel.resolution==="linked"&&number!=null?source.capabilities.filter(row=>row.section==="outputs"&&row.output_number===number&&!displayed.has(row.entity_id)):[];
      const directOutput=exactOutput&&!linked.includes(exactOutput)&&!displayed.has(exactOutput.entity_id)?exactOutput:null;
      // Each native input role needs its own read-only measurement; only
      // output editors are deduplicated across relations.
      const measurement=includeReadback?this.linkedMeasurement(rel):null;
      // A role is the heading of the native measurement itself, not a
      // second technical assignment row followed by an unrelated value.
      if(measurement&&rel.function_role&&this.tab==="devices"){
        const label=this.t(rel.function_role)+" · "+this.capabilityLabel(measurement);
        const navigation=source&&source.id!==asset.id?'<button data-source-object="'+escape(source.id)+'">'+escape(this.t("open_source"))+'</button>':"";
        return '<div class="function-role-reading">'+this.detail(measurement,false,label)+navigation+'</div>';
      }
      for(const row of linked)displayed.add(row.entity_id);
      if(directOutput)displayed.add(directOutput.entity_id);
      const description=rel.resolution==="last_known"?this.t(this.tab==="engineering"?"last_known":"network_unresolved"):rel.resolution==="ambiguous"?this.t(this.tab==="engineering"?"mapping_ambiguous":"network_unresolved"):rel.resolution==="unassigned"?this.t("unassigned_reference"):rel.resolution==="unresolved"?this.t("network_unresolved"):rel.resolution==="stored_reference"?this.t("stored_reference"):source?this.objectTitle(source):targets.length?targets.map(item=>this.objectTitle(item)).join(" · "):this.t("native_reference_only");
      const reference=rel.candidate_numbers?.join(" / ")||rel.number;
      const nativeSource=[rel.source_slot,...(rel.source_slots||[]),rel.source_port||(rel.source_output_number!=null?"R"+rel.source_output_number:null)].filter(Boolean).join(" · ");
      const evidence=this.tab==="engineering"&&source?(rel.source_entity?source.capabilities.filter(row=>row.entity_id===rel.source_entity):rel.source_output_number!=null?source.capabilities.filter(row=>row.section==="outputs"&&row.output_number===rel.source_output_number):[]):[];
      const sourceEvidence=evidence.map(row=>this.entityLink(row)).join(" · ");
      return '<div class="line"><div class="grow"><strong>'+escape(this.t(rel.function_role||rel.kind))+(this.tab==="engineering"||!rel.function_role?' '+escape(reference):'')+'</strong><div class="muted">'+escape([this.tab==="engineering"&&(source||targets.length)?this.t("mapping_linked"):null,description,nativeSource,this.tab==="engineering"&&rel.reference_quality&&rel.reference_quality!=="read"?this.t(rel.reference_quality):null].filter(Boolean).join(" · "))+'</div>'+(this.tab==="engineering"&&rel.parameter?'<small>'+escape(rel.parameter)+'</small>':"")+(sourceEvidence?'<div>'+sourceEvidence+'</div>':"")+'</div>'+([...(source?[source]:[]),...targets].filter(item=>item.id!==asset.id).map(item=>'<button data-source-object="'+escape(item.id)+'">'+escape(targets.length?this.objectTitle(item):this.t("open_source"))+'</button>').join(""))+'</div>'+(linked.length?this.outputRows(linked,outputEditable&&this.ownsOutput(rel)&&this.object===asset.id):"")+(directOutput?this.detail(directOutput,false):"")+(measurement?this.detail(measurement,false):"");
    }).join("");
    return wrapped?'<section class="object-group"><h3>'+escape(this.t("relations"))+'</h3>'+content+'</section>':content;
  }
  objectSection(asset,key,body,open=false,kind=""){
    const disclosure=escape(JSON.stringify(["object-section",asset.id,key]));
    const technical=key==="technical_information";
    return '<details class="object-group '+kind+'" data-disclosure="'+disclosure+'" '+(technical?'data-object-technical="'+escape(asset.id)+'" ':"")+(open?"open":"")+'><summary>'+escape(this.t(key))+'</summary>'+(body===null?"":'<div class="object-group-body"'+(technical?' data-technical-content':"")+'>'+(body||'<p class="subtle-note">'+escape(this.t("not_confirmed"))+'</p>')+'</div>')+'</details>';
  }
  ownsOutput(rel){
    return rel.kind==="relay_assignment"||rel.kind==="analog_assignment";
  }
  operationalRelations(asset){
    // Raw candidate IDs remain available in Native assignments/Engineering.
    // Only a known functional role or admitted relation belongs in operation.
    // Positive conflicts remain visible; absence of evidence is not inactivity.
    const relations=asset.relations||[];
    const assignedReference=relations.some(rel=>rel.function_role==="function_reference_relay"&&rel.resolution==="linked"&&rel.function_applicable!==false&&!rel.function_technical_only);
    return relations.filter(rel=>{
      if(rel.function_applicable===false||rel.function_technical_only)return false;
      if(rel.resolution==="unassigned"&&rel.function_applicable!==true)return false;
      if(assignedReference&&rel.function_role==="function_reference_relay"&&rel.resolution==="unassigned")return false;
      if(rel.resolution==="linked"||rel.resolution==="ambiguous")return true;
      if(rel.function_role||rel.function_applicable===true)return true;
      if(["sensor_reference","output_reference"].includes(rel.kind))return false;
      if(["actor_reference","function_reference","weekly_reference"].includes(rel.kind))return false;
      return true;
    });
  }
  confirmedInventorySummary(asset,row){
    // The native inventory entity remains readable (including its RPT
    // attributes), but the same confirmed mode is already in the header.
    const native=asset.native_function,state=this.state(row);
    return row.role==="function_inventory"&&this.valid(row)
      &&native?.status==="configured"&&!native.identity_conflict
      &&["enabled","disabled","switch_controlled"].includes(native.activity_mode)
      &&state?.state===native.activity_mode
      &&state.attributes?.native_function_slot===asset.native_slot;
  }
  objectDetail(asset,selected=this.current()?.objects.find(item=>item.id===this.object),technicalOpen=true){
    const byPriority=(a,b)=>(b.priority||0)-(a.priority||0)||String(a.name).localeCompare(String(b.name));
    const technicalRows=asset.capabilities.filter(row=>row.depth!=="diagnostics"&&!this.isDiscoveryRow(row)&&(row.depth==="engineering"||row.transport_only||row.role==="module_command"||this.status(row)==="module_not_observed"||this.status(row)==="input_unconfirmed"&&!row.renamed||this.confirmedInventorySummary(asset,row)));
    const technicalIds=new Set(technicalRows.map(row=>row.entity_id));
    const visible=this.visibleRows(asset,"devices").filter(row=>!technicalIds.has(row.entity_id)&&!this.isDiscoveryRow(row));
    // Only positive native inactivity belongs in Not configured. An
    // unavailable, unverified or conflicting applicable control stays visible.
    const inactiveRows=[],outputs=[],ordinary=[];
    for(const row of visible){
      if(!row.control&&!this.valid(row)&&(this.status(row)==="inactive"||row.function_applicable===false))inactiveRows.push(row);
      else if(row.section==="outputs"&&row.output_number!=null)outputs.push(row);
      else if(!row.transport_only)ordinary.push(row);
    }
    const allRelations=asset.relations||[];
    const relations=this.operationalRelations(asset);
    // Only the controller profile supplies functional roles; the UI groups
    // the already authorized rows and exact read-only relations.
    const groups=new Map();
    const groupFor=key=>{if(!groups.has(key))groups.set(key,{rows:[],relations:[],readOnly:[]});return groups.get(key);};
    for(const row of ordinary)if(row.function_group&&!row.schedule)groupFor(row.function_group).rows.push(row);
    for(const rel of relations)if(rel.function_group)groupFor(rel.function_group).relations.push(rel);
    const nativeOwners=this.nativePropertyNames(asset);
    const nativeValues=this.readOnlyRows(asset,nativeOwners);
    const sampled=[],readOnly=[],inactiveReadOnly=[],diagnosticReadOnly=[];
    for(const row of nativeValues){
      const [name,item]=row;
      if(!item.technical_only&&item.applicability!=="inactive"&&["status","history"].includes(item.value_kind))sampled.push(row);
      else if(!item.technical_only&&item.applicability==="applicable"&&!nativeOwners.has(name)){
        if(item.function_group)groupFor(item.function_group).readOnly.push(row);
        else readOnly.push(row);
      }
      else if(!item.technical_only&&item.applicability==="inactive")inactiveReadOnly.push(row);
      // A competing read remains diagnostic evidence, never another editor.
      else diagnosticReadOnly.push(row);
    }
    const measurements=[],preferences=[],operation=[];
    for(const row of ordinary){
      if(row.function_group&&!row.schedule)continue;
      if(row.depth==="status"&&row.role!=="configured_activity")measurements.push(row);
      else if(row.depth==="settings"&&!row.schedule&&row.role!=="configured_activity")preferences.push(row);
      else if(!row.schedule)operation.push(row);
    }
    for(const rows of [measurements,preferences,operation])rows.sort(byPriority);
    const inputs=relations.filter(row=>row.kind==="sensor_reference"&&!row.function_group);
    const linkedOutputs=relations.filter(row=>row.kind!=="sensor_reference"&&row.kind!=="weekly_reference"&&!row.function_group).sort((a,b)=>Number(this.ownsOutput(b))-Number(this.ownsOutput(a)));
    const order=["function_activation","function_thermostat_a","function_thermostat_b","function_thermostat_1","function_thermostat_2","function_thermostat_3","function_thermostat_4","function_thermostat_5","function_differential","function_target","function_flow","function_reference_logic","function_timing","function_mixer","function_meter_inputs","function_conditions"];
    // One RPT group per profile-owned role. A group combines its readings,
    // settings and references without reproducing the physical entity owner.
    const displayed=new Set(asset.capabilities.map(row=>row.entity_id));
    // Reserve the existing editable ungrouped outputs before rendering the
    // read-only role references. Otherwise a duplicate could hide the editor.
    const outputRelations=this.relationView(asset,linkedOutputs,false,true,true,displayed);
    const inputRelations=this.relationView(asset,inputs,false,true,true,displayed);
    const rank=key=>order.includes(key)?order.indexOf(key):order.length;
    const grouped=Array.from(groups.entries()).sort((a,b)=>rank(a[0])-rank(b[0])).map(([key,group])=>{
      const groupRows=group.rows.sort(byPriority);
      const inputRelations=group.relations.filter(rel=>rel.kind==="sensor_reference");
      const otherRelations=group.relations.filter(rel=>rel.kind!=="sensor_reference");
      const inputReadback=this.relationView(asset,inputRelations,false,true,false,displayed);
      const body=(inputReadback?'<div class="function-measurements">'+inputReadback+'</div>':"")
        +groupRows.map(row=>this.detail(row,row.depth!=="status")).join("")
        +this.readOnlySettings(asset,group.readOnly,false)
        +this.relationView(asset,otherRelations,false,true,false,displayed);
      return body?'<section class="function-condition"><h4>'+escape(this.t(key))+'</h4>'+body+'</section>':"";
    }).join("");
    const linkedMeasurementAvailable=relations.some(rel=>{const row=this.linkedMeasurement(rel);return row&&this.valid(row);})||ordinary.some(row=>row.function_group&&row.depth==="status"&&this.valid(row));
    const measured=measurements.length?'<div class="function-measurements">'+this.measurementRows(asset,measurements)+'</div>':linkedMeasurementAvailable||!(asset.object_kind==="circuit"||relations.some(rel=>rel.kind==="sensor_reference"))?"":'<p class="subtle-note">'+escape(this.t("unconfirmed"))+'</p>';
    // A linked output can be shown in its physical card and in several
    // logical cards, but the selected visible object owns its inline editor.
    const reservedOutputs=(selected&&selected.id!==asset.id?this.operationalRelations(selected):[])
      .filter(rel=>this.ownsOutput(rel)&&!rel.function_group&&rel.resolution==="linked"&&rel.source_object===asset.id)
      .map(rel=>rel.source_output_number??asset.capabilities.find(row=>row.entity_id===rel.source_entity&&row.role==="actual_speed")?.output_number);
    const operated=operation.map(row=>this.detail(row,row.depth!=="status")).join("")+(outputs.length?this.outputRows(outputs,true,reservedOutputs):"");
    const schedule=ordinary.filter(row=>row.schedule&&(!row.program||!row.day)).map(row=>this.detail(row,true)).join("")+this.weekView(Boolean(this.current()?.settings)&&(this.object===asset.id||asset.object_kind==="weekly_program"),asset.id,selected);
    const configured=grouped+preferences.map(row=>this.detail(row,true)).join("")+this.readOnlySettings(asset,readOnly,false)+schedule+(this.editor?.assetId===asset.id?this.editorView():"")+this.changesView(asset.id);
    const inactive=inactiveRows.map(row=>this.detail(row,false)).join("")+this.readOnlySettings(asset,inactiveReadOnly,false);
    const admittedRelations=new Set(relations);
    const references=this.relationView(asset,allRelations.filter(rel=>!admittedRelations.has(rel)),false,false);
    const technical=technicalOpen?'<div class="line"><span>'+escape(this.nativeTitle(asset))+'</span><span>'+escape(this.assetStatusLabel(asset))+'</span></div>'+(asset.native_serial?'<div class="line"><span>'+escape(this.t("serial_number"))+'</span><span>'+escape(asset.native_serial)+'</span></div>':"")+this.technicalDetails(technicalRows,asset)+this.readOnlySettings(asset,diagnosticReadOnly,true):null;
    const measurementBody=measured+inputRelations+this.readOnlySettings(asset,sampled,false);
    const operationBody=operated+outputRelations;
    return (measurementBody?this.objectSection(asset,"measurements",measurementBody,true):"")
      +(operationBody?this.objectSection(asset,"outputs_operation",operationBody,true):"")
      +(configured?this.objectSection(asset,"configuration",configured,true,"function-configuration"):"")
      +(inactive?this.objectSection(asset,"not_configured",inactive):"")
      +(references?this.objectSection(asset,"relations",references):"")
      +this.objectSection(asset,"technical_information",technical,technicalOpen&&Boolean(this.shadowRoot));
  }
  renameView(asset){
    if(!asset.rename_allowed||!this.current()?.settings)return "";
    if(this.renameObject!==asset.id)return '<div class="toolbar"><button data-rename-object="'+escape(asset.id)+'">'+escape(this.t("rename"))+'</button></div>';
    return '<div class="toolbar"><label>'+escape(this.t("user_name"))+' <input id="rename-input" value="'+escape(this.renameDraft??asset.name??"")+'"></label><button data-rename-save="'+escape(asset.id)+'" '+(this.renamePending?"disabled":"")+'>'+escape(this.t("save"))+'</button><button data-rename-cancel>'+escape(this.t("cancel"))+'</button></div>';
  }
  async renameDevice(id,value){
    const asset=this.current()?.objects.find(item=>item.id===id);
    if(!asset?.rename_allowed||!this.current()?.settings||this.renamePending||typeof value!=="string")return;
    const context=this.context;
    this.renamePending=true;
    try{
      await this._hass.callWS({type:"config/device_registry/update",device_id:id,name_by_user:value.trim()||null});
      if(this.context===context){this.renameObject="";this.notice=this.t("rename_confirmed");await this.load();}
    }catch{if(this.context===context)this.notice=this.t("rename_failed");}
    finally{this.renamePending=false;this.render();}
  }
  devicesView(){
    // The existing mounted disclosures are the only expansion state.
    // Avoid rendering every device's full control/technical tree on each
    // telemetry update while its card is collapsed.
    const open=new Set(this.renderedView===JSON.stringify([this.context,"devices",""])?Array.from(this.shadowRoot?.querySelectorAll("[data-device-card]")||[]).filter(card=>card.open).map(card=>card.dataset.deviceCard):[]);
    if(this.object)open.add(this.object);
    const groups=[["gateway","gateway"],["physical","physical_devices"],["logical","logical_functions"],["source","technical_information"]];
    const categories=[["all","all"],["physical","physical_devices"],["logical","logical_functions"]];
    if((this.current()?.objects||[]).some(asset=>this.category(asset)==="source"))categories.push(["source","technical_information"]);
    const query=(this.objectQuery||"").toLocaleLowerCase(this.language());
    const assets=(this.current()?.objects||[]).filter(asset=>this.visibleObject(asset)&&(!this.objectCategory||this.objectCategory==="all"||this.category(asset)===this.objectCategory||this.objectCategory==="physical"&&this.category(asset)==="gateway")&&(!query||[this.objectTitle(asset),this.nativeTitle(asset),asset.native_serial].some(value=>String(value||"").toLocaleLowerCase(this.language()).includes(query))));
    const selected=assets.find(asset=>asset.id===this.object)||null;
    const technicalOpen=new Set(Array.from(this.shadowRoot?.querySelectorAll("[data-object-technical]")||[]).filter(section=>section.open).map(section=>section.dataset.objectTechnical));
    const renderCard=asset=>'<details class="device-card" data-device-card="'+escape(asset.id)+'" data-disclosure="'+escape(JSON.stringify(["object",asset.id]))+'" style="--owner-accent:'+this.ownerAccent(asset)+'" '+(open.has(asset.id)?"open":"")+'><summary data-object-summary="'+escape(asset.id)+'">'+this.identity(asset)+'</summary>'+(open.has(asset.id)?'<div class="object-body">'+this.renameView(asset)+this.objectDetail(asset,selected,technicalOpen.has(asset.id))+'</div>':"")+'</details>';
    const grouped=groups.map(([category,label])=>{
      const rows=assets.filter(asset=>asset!==selected&&this.category(asset)===category);
      return rows.length?'<section data-object-group="'+category+'"><h2>'+escape(this.t(label))+'</h2><div class="device-list">'+rows.map(renderCard).join("")+'</div></section>':"";
    }).join("");
    return '<h1>'+escape(this.t("devices"))+'</h1>'+this.visibilityFilters()+'<div class="toolbar"><input id="object-search" type="search" aria-label="'+escape(this.t("search_objects"))+'" placeholder="'+escape(this.t("search_objects"))+'" value="'+escape(this.objectQuery||"")+'">'+categories.map(([category,label])=>'<button data-category="'+category+'" class="'+((this.objectCategory||"all")===category?"active":"")+'">'+escape(this.t(label))+'</button>').join("")+'</div><div class="device-list">'+(selected?'<section data-selected-object="'+escape(selected.id)+'">'+renderCard(selected)+'</section>':"")+grouped+'</div>';
  }
  settingsView(){
    const installation=this.current(),options=installation?.installation_configuration||{};
    const value=(key,unit="")=>{
      const raw=options[key];
      return raw==null?this.t("not_confirmed"):typeof raw==="boolean"?this.optionLabel(raw?"On":"Off"):typeof raw==="number"?(raw===0&&["http_minimum","vbus_maximum","http_packet_freshness","vbus_operational_minimum"].includes(key)?this.t("automatic_option"):this.formatNumber(raw)+unit):String(raw);
    };
    const line=(key,label=key,unit="")=>key in options?'<div class="line"><span>'+escape(this.t(label))+'</span><strong>'+escape(value(key,unit))+'</strong></div>':"";
    const effective=(role,label,path,unit)=>{
      const row=this.rows().find(item=>item.role===role);
      if(!row)return "";
      const raw=this.valid(row)?path.reduce((obj,key)=>obj?.[key],this.state(row)?.attributes):null;
      return '<div class="line"><span>'+escape(this.t(label))+'</span><strong>'+escape(typeof raw==="number"&&Number.isFinite(raw)?this.formatNumber(raw)+unit:this.t("not_confirmed"))+'</strong></div>';
    };
    const configure='<a href="/config/integrations/integration/deltasol">'+escape(this.t("configure"))+'</a>';
    return '<h1>'+escape(this.t("settings"))+'</h1><p class="muted">'+escape(installation?.name||"RESOL")+'</p><div class="grid"><section class="card"><h2>'+this.pageHeading("gateway_connection","mdi:lan-connect")+'</h2>'+line("gateway_type")+line("gateway_host")+line("gateway_port")+line("http_credentials")+line("vbus_credentials")+'<p>'+configure+'</p></section><section class="card"><h2>'+this.pageHeading("communication_preferences","mdi:tune")+'</h2>'+line("http_minimum","Minimum polling (0 = automatic)"," s")+effective("http_communication","Effective polling",["effective_poll_interval_seconds"]," s")+line("http_packet_freshness","HTTP packet freshness limit"," s")+effective("http_communication","Effective packet freshness limit",["effective_packet_age_seconds"]," s")+line("vbus_operational_minimum","Configured operating minimum"," s")+effective("vbus_communication","Operating refresh target",["effective_timing","operational_target_seconds"]," s")+line("static_refresh","Static parameter refresh"," s")+line("structural_refresh","Structural discovery interval"," s")+line("performance_recalibration_days","Performance recalibration"," d")+line("vbus_maximum","Maximum communication load"," %")+effective("vbus_communication","Effective communication load",["effective_timing","communication_load","target_percent"]," %")+line("performance_option")+line("keep_connected_option")+line("command_only_option")+'</section><section class="card"><h2>'+this.pageHeading("application_preferences","mdi:view-dashboard-outline")+'</h2>'+line("dashboard_option")+line("engineering_option")+'</section></div><p class="muted">'+escape(this.t("configure_help"))+'</p>';
  }
  pageHeading(key,icon){
    return '<ha-icon icon="'+escape(icon)+'" aria-hidden="true"></ha-icon> '+escape(this.t(key));
  }
  isDiscoveryRow(row){return ["configuration_discovery","configuration_discovery_status","configuration_discovery_progress"].includes(row.role);}
  engineeringDiscovery(expanded=Boolean(this.shadowRoot?.querySelector("[data-engineering-discovery]")?.open)){
    const row=this.rows().find(row=>row.role==="configuration_discovery_status");
    const hardware=row&&this.state(row)?.attributes?.hardware_discovery;
    const http=this.rows().find(row=>row.role==="http_communication");
    const gateway=http&&this.state(http)?.attributes?.gateway_discovery;
    const gatewayFields=gateway?["product","firmware","specification_revision_known"].filter(key=>key in gateway).map(key=>'<div class="line"><span>'+escape(this.t({product:"Product",firmware:"Firmware",specification_revision_known:"Specification revision known"}[key]))+'</span><strong>'+escape(gateway[key]==null?this.t("not_confirmed"):this.t(String(gateway[key])))+'</strong></div>').join(""):"";
    const licences=Object.entries(gateway?.licensed_features||{}).map(([name,value])=>'<div class="line"><span>'+escape(name)+'</span><strong>'+escape(this.t(value==null?"not_confirmed":value?"licensed":"not_licensed"))+'</strong></div>').join("");
    return '<section class="card"><details data-disclosure="engineering-discovery" data-engineering-discovery '+(expanded?"open":"")+'><summary>'+this.pageHeading("hardware_inventory","mdi:chip")+'</summary>'+(expanded?'<div data-hardware-content data-inventory-content>'+((gatewayFields||licences)?'<h3>'+escape(this.t("gateway_identity"))+'</h3>'+gatewayFields+licences:"")+(hardware?this.hardwareDiscoveryDetails(row,hardware):'<p class="muted">'+escape(this.t("not_confirmed"))+'</p>')+'</div>':"")+'</details></section>';
  }
  functionalInventory(expanded=Boolean(this.shadowRoot?.querySelector("[data-engineering-functions]")?.open)){
    const shell='<section class="card"><details data-disclosure="functional-inventory" data-engineering-functions '+(expanded?"open":"")+'><summary>'+this.pageHeading("functional_inventory","mdi:shape-outline")+'</summary>';
    if(!expanded)return shell+'</details></section>';
    const row=this.rows().find(item=>item.role==="configuration_discovery_status");
    const hardware=row&&this.state(row)?.attributes?.hardware_discovery;
    const objects=this.current()?.objects||[];
    const functions=Object.entries(hardware?.native_function_inventory?.functions||{});
    const evidence=hardware?.native_function_inventory?.evidence_summary;
    const slotEvidence=slot=>{
      const record=evidence?.by_slot?.[slot];
      if(!record)return escape(this.t("not_confirmed"));
      const counts=(rows,prefix)=>Object.entries(rows||{}).map(([key,value])=>'<div>'+escape(this.t(prefix+key))+': '+escape(this.formatNumber(value))+'</div>').join("");
      const references=counts(record.references,"reference_");
      const mapping=counts(record.mapping_evidence,"");
      const applicability=counts(record.read_only_applicability,"rpt_applicability_");
      const quality=counts(record.applicable_read_only_quality,"");
      const controlReasons=counts(record.applicable_control_reasons,"");
      const completion=record.completion_evidence;
      const review=completion?'<details data-disclosure="'+escape(JSON.stringify(["function-completion",slot]))+'"><summary>'+escape(this.t("fully_understood")+": "+this.t(record.fully_understood?"confirmed":"not_confirmed"))+'</summary>'+
        [["identity_confirmed",completion.identity_confirmed?"confirmed":"not_confirmed"],["activity",completion.activity],["scope_confirmed",completion.scope_confirmed?"confirmed":"not_confirmed"],["Expected",completion.expected_property_count],["Expected references",completion.expected_reference_count]].map(([label,value])=>'<div>'+escape(this.t(label))+': '+escape(typeof value==="number"?this.formatNumber(value):this.t(value??"not_confirmed"))+'</div>').join("")+
        Object.entries(completion.unresolved_properties||{}).map(([name,reason])=>'<div>'+escape(name)+': '+escape(this.t(reason))+'</div>').join("")+
        Object.entries(completion.unresolved_references||{}).map(([name,reason])=>'<div>'+escape(name)+': '+escape(this.t(reason))+'</div>').join("")+'</details>':"";
      return review+((references||mapping||applicability||quality||controlReasons)?references+(mapping?'<div class="muted">'+escape(this.t("mapping_inventory"))+'</div>'+mapping:"")+(applicability?'<div class="muted">'+escape(this.t("rpt_read_only"))+'</div>'+applicability:"")+(quality?'<div class="muted">'+escape(this.t("status"))+'</div>'+quality:"")+(controlReasons?'<div class="muted">'+escape(this.t("rpt_read_only"))+' · '+escape(this.t("not_confirmed"))+'</div>'+controlReasons:""):review?"":escape(this.t("not_confirmed")));
    };
    const shown=new Set(),groups=new Map();
    const add=(family,html)=>{
      if(!groups.has(family))groups.set(family,[]);
      groups.get(family).push(html);
    };
    const owner=asset=>objects.find(item=>item.id===asset?.physical_owner);
    const objectLink=asset=>asset?'<button data-source-object="'+escape(asset.id)+'">'+escape(this.objectTitle(asset))+'</button>':escape(this.t("not_confirmed"));
    const activity=fn=>fn.identity_conflict?"mapping_ambiguous":fn.status==="unused"?"slot_free":fn.status==="unknown"?"unknown":fn.family==="weekly"?(fn.initialized===true?"program_initialized":fn.initialized===false?"program_not_initialized":"not_confirmed"):["disabled","enabled","switch_controlled"].includes(fn.activity_mode)?"activity_"+fn.activity_mode:"not_confirmed";
    const family=fn=>["arrangement","heating_optional","heating_circuit","heating_shared","heat_meter","weekly"].includes(fn.family)?fn.family:fn.family?.startsWith("solar")?"solar":"other";
    for(const [slot,fn] of functions){
      // Only the backend's controller-scoped native projection may link a slot.
      const matches=objects.filter(asset=>asset.native_slot===slot&&asset.native_function&&asset.physical_owner);
      const matched=matches.length===1?matches[0]:null;
      if(matched)shown.add(matched.id);
      const asset=fn.status==="unused"?null:matched;
      add(family(fn),'<tr><td>'+escape(slot)+'</td><td>'+escape(NATIVE_FUNCTION_TYPES[this.language()]?.[fn.type]||(fn.type?this.t(fn.type):this.t("not_confirmed")))+'</td><td>'+escape(fn.number??this.t("not_confirmed"))+'</td><td>'+objectLink(asset)+(owner(asset)?'<div class="muted">'+escape(this.objectTitle(owner(asset)))+'</div>':"")+'</td><td>'+escape(this.t(activity(fn)))+'</td><td>'+slotEvidence(slot)+'</td></tr>');
    }
    for(const asset of objects.filter(item=>this.category(item)==="logical"&&!shown.has(item.id)&&item.native_function==null)){
      const group=asset.object_kind==="weekly_program"?"weekly":["collector","store","solar_function"].includes(asset.object_kind)?"solar":"other";
      add(group,'<tr><td>'+escape(asset.native_slot||this.t("not_confirmed"))+'</td><td>'+escape(this.nativeTitle(asset))+'</td><td>'+escape(asset.object_number??this.t("not_confirmed"))+'</td><td>'+objectLink(asset)+(owner(asset)?'<div class="muted">'+escape(this.objectTitle(owner(asset)))+'</div>':"")+'</td><td>'+escape(this.t("not_confirmed"))+'</td><td>'+escape(this.t("not_confirmed"))+'</td></tr>');
    }
    const header=["native_slot","native_type","native_instance","function_name","native_activity","mapping_inventory"].map(key=>'<th>'+escape(this.t(key))+'</th>').join("");
    const count=[...groups.values()].reduce((sum,rows)=>sum+rows.length,0);
    const metric=(key,value)=>'<div class="line"><span>'+escape(this.t(key))+'</span><strong>'+escape(value==null?this.t("not_confirmed"):this.formatNumber(value))+'</strong></div>';
    const metrics=evidence?'<div>'+metric("configured_slots",evidence.configured_slots)+metric("activity_confirmed",evidence.activity_confirmed)+metric("fully_understood",evidence.fully_understood)+Object.entries(evidence.reference_evidence||{}).map(([key,value])=>metric("reference_"+key,value)).join("")+'</div>':"";
    return shell+'<div data-inventory-content>'+metrics+(count?[...groups].map(([group,rows])=>'<details data-disclosure="'+escape(JSON.stringify(["function-family",group]))+'"><summary>'+escape(this.t("family_"+group))+' · '+rows.length+'</summary><div style="overflow:auto"><table><thead><tr>'+header+'</tr></thead><tbody>'+rows.join("")+'</tbody></table></div></details>').join(""):'<p class="muted">'+escape(this.t("not_confirmed"))+'</p>')+'</div></details></section>';
  }
  mappingInventory(expanded=Boolean(this.shadowRoot?.querySelector("[data-engineering-mapping]")?.open)){
    const shell='<section class="card"><details data-disclosure="mapping-inventory" data-engineering-mapping '+(expanded?"open":"")+'><summary>'+this.pageHeading("mapping_inventory","mdi:source-branch")+'</summary>';
    if(!expanded)return shell+'</details></section>';
    const objects=this.current()?.objects||[];
    const selected=objects.filter(asset=>(!this.object||asset.id===this.object)&&(asset.relations||[]).length);
    const rows=selected.map(asset=>'<details data-disclosure="'+escape(JSON.stringify(["mapping-object",asset.id]))+'"><summary>'+escape(this.objectTitle(asset))+' · '+asset.relations.length+'</summary><div class="toolbar"><button data-source-object="'+escape(asset.id)+'">'+escape(this.t("view_object"))+'</button></div>'+this.relationView(asset,asset.relations,false,false)+'</details>');
    return shell+'<div data-inventory-content>'+(rows.length?rows.join(""):'<p class="muted">'+escape(this.t("no_mapping_evidence"))+'</p>')+'</div></details></section>';
  }
  nativePropertyNames(asset){
    // Exact current native identity, never an entity label or another slot.
    const slots=new Set([asset.native_slot??null,asset.native_function?.native_alias??asset.native_slot??null]);
    const current=new Set();
    for(const row of this.visibleRows(asset,"devices")){
      if(!["number","select","switch","text"].includes(row.kind)||!this.valid(row))continue;
      const attrs=this.state(row)?.attributes;
      if(attrs?.command_identity_current===true&&attrs.observation_quality==="available"
        &&slots.has(attrs.native_function_slot??null)&&typeof attrs.parameter==="string")current.add(attrs.parameter);
    }
    return current;
  }
  readOnlyRows(asset,current=this.nativePropertyNames(asset)){
    // Native HA publishes one property owner per function or physical device.
    // Never merge another slot's attributes or choose between competing values.
    const owners=asset.capabilities.filter(row=>this.valid(row)).map(row=>this.state(row)?.attributes).filter(attributes=>attributes?.rpt_settings&&(attributes.native_function_slot??null)===(asset.native_slot??null));
    if(owners.length>1)return [["", {label:"mapping_ambiguous",quality:"not_confirmed",applicability:"not_confirmed"}]];
    if(!owners.length)return [];
    // Only an exact cached copy of a current ordinary property is redundant.
    // Current independent reads or conflicts remain in diagnostics.
    return Object.entries(owners[0].rpt_settings).filter(([name,item])=>
      item.quality!=="cached"||item.applicability!=="applicable"||item.technical_only||["status","history"].includes(item.value_kind)||!current.has(name));
  }
  readOnlyLabel(name,item){
    if(item.translation_key)return this.capabilityLabel(item);
    const label=item.label||name,translated=this.t(label);
    return translated!==label?translated:this.nativeLabelTranslation(label)||label;
  }
  readOnlySettings(asset,rows=this.readOnlyRows(asset),wrapped=true){
    if(!rows.length)return "";
    const value=item=>item.value==null?(item.raw!=null?this.formatNumber(item.raw)+" · "+this.t(item.quality):this.t(item.quality)):typeof item.value==="boolean"?this.optionLabel(item.value?"On":"Off"):typeof item.value==="number"?this.formatNumber(item.value):item.label==="runtime_status"&&RUNTIME_STATUS_COPY.en["runtime_"+item.value]?this.t("runtime_"+item.value):item.label==="runtime_reason"&&HEATING_REASON_KEYS.includes(item.value)?this.t("reason_"+item.value):String(item.value);
    const review=item=>{
      const evidence=item.control_review;
      if(!evidence||(!wrapped&&evidence.contract==="not_bound"))return "";
      const reason=this.t(evidence.reason);
      return '<small style="display:block">'+escape(reason===evidence.reason?reason.replaceAll("_"," "):reason)+'</small>'+(wrapped?(evidence.binding_reasons||[]).map(reason=>'<small style="display:block">'+escape(reason)+'</small>').join(""):"");
    };
    const line=([name,item],technical=false)=>'<div class="line"><div class="grow"><span>'+escape(this.readOnlyLabel(name,item))+'</span>'+(technical&&item.label&&item.label!==name?'<small>'+escape(name)+'</small>':"")+'<small style="display:block">'+escape(this.t(technical?"rpt_applicability_"+(item.applicability||"not_confirmed"):"rpt_read_only"))+'</small>'+review(item)+ (item.technical_only||["status","history"].includes(item.value_kind)?'<small>'+escape(this.t("last_observed")+": "+(item.observed_at||this.t("not_confirmed")))+'</small>':"")+'</div><strong>'+escape(value(item)+(item.value!=null&&item.unit?" "+item.unit:""))+(item.quality!=="read"&&item.value!=null?' · '+escape(this.t(item.quality)):"")+'</strong></div>';
    if(!wrapped)return rows.map(row=>line(row,row[1].applicability!=="applicable")).join("");
    return '<h4>'+escape(this.t("rpt_other_settings"))+' ('+rows.length+')</h4>'+rows.map(row=>line(row,true)).join("");
  }
  registryResetView(state,busy){
    const plan=state?.reset,result=state?.resetResult;
    const evidence=result?.registry_readback;
    const retainedChanged=[...(evidence?.retained_entities_changed||[]),...(evidence?.retained_devices_changed||[])];
    const reappeared=[...(evidence?.removed_entities_reappeared||[]),...(evidence?.removed_devices_reappeared||[])];
    const readback=evidence?'<p role="status">'+escape(this.t("reset_readback_"+(evidence.status==="observed"?"observed":"incomplete")))+'</p>'+(evidence.inventory_status?'<p class="muted">'+escape(this.t("reset_inventory_"+evidence.inventory_status))+'</p>':"")+[[this.t("reset_retained_changed"),retainedChanged],[this.t("reset_removed_reappeared"),reappeared],[this.t("reset_references_changed"),evidence.retained_references_changed||[]],[this.t("reset_references_unverified"),evidence.retained_references_unverified||[]],[this.t("reset_rebuilt_native"),(evidence.rebuilt_native||[]).map(row=>row.entity_id)],[this.t("reset_pending_native"),(evidence.pending_native_rebuild||[]).map(row=>row.kind+": "+row.unique_id)],[this.t("reset_unresolved_owners"),(evidence.unresolved_native_owners||[]).map(row=>row.kind+": "+row.unique_id)]].filter(([,rows])=>rows.length).map(([label,rows])=>'<details><summary>'+escape(label)+' ('+rows.length+')</summary>'+rows.map(id=>'<div class="line">'+escape(id)+'</div>').join("")+'</details>').join(""):"";
    const reviewGroup=(label,rows)=>rows?.length?'<h4>'+escape(this.t(label))+' ('+rows.length+')</h4>'+rows.map(row=>'<div class="line"><span>'+escape(row.entity_id||row.name||row.device_id)+'</span><small>'+escape(row.reason?this.t(row.reason):"")+' '+escape((row.references||[]).join(", "))+'</small></div>').join(""):"";
    return '<div class="toolbar"><button data-registry-reset="reset_preview" '+(busy?"disabled":"")+'>'+escape(this.t("reset_preview"))+'</button><button data-registry-reset="reset_status" '+(busy?"disabled":"")+'>'+escape(this.t("reset_status"))+'</button></div>'+(state?.noResetResult?'<p role="status">'+escape(this.t("reset_no_result"))+'</p>':"")+(plan?'<p>'+escape(this.t("reset_to_remove"))+': '+plan.remove.length+' · '+escape(this.t("reset_devices"))+': '+(plan.remove_devices||[]).length+' · '+escape(this.t("reset_protected"))+': '+plan.retained_count+'</p><details data-disclosure="registry-reset-review"><summary>'+escape(this.t("reset_preview"))+'</summary>'+reviewGroup("reset_to_remove",plan.remove)+reviewGroup("reset_devices",plan.remove_devices)+reviewGroup("reset_protected",plan.protected)+reviewGroup("reset_protected_devices",plan.protected_devices)+reviewGroup("reset_expected_native",(plan.expected_native||[]).map(row=>({name:row.kind+": "+row.unique_id})))+'</details><p class="muted">'+escape(this.t("reset_confirm"))+'</p><div class="toolbar"><button data-registry-reset="export" '+(busy?"disabled":"")+'>'+escape(this.t("reset_export"))+'</button><button data-registry-reset="reset" '+(busy?"disabled":"")+'>'+escape(this.t("reset_apply"))+'</button></div>':"")+(result?'<p role="status">'+escape(this.t("reset_removed"))+': '+result.removed.length+' · '+escape(this.t("reset_devices"))+': '+(result.removed_devices||[]).length+' · '+escape(this.t(result.reload_succeeded?"reset_reload_ok":"reset_reload_failed"))+(result.failure?' · '+escape(result.failure):"")+'</p>'+readback:"");
  }
  exportRegistryReview(plan){
    const url=URL.createObjectURL(new Blob([JSON.stringify(plan,null,2)],{type:"application/json"}));
    const link=document.createElement("a");link.href=url;link.download="resol-registry-review.json";link.click();setTimeout(()=>URL.revokeObjectURL(url),0);
  }
  async reviewRegistryReset(action){
    if(this.tab!=="engineering"||!this.current()?.engineering||this.projectionUnavailable||this._hass?.connected===false)return;
    const prior=this.registryCleanup?.context===this.context?this.registryCleanup:null;
    if(prior?.busy)return;
    if(action==="export"){if(prior?.reset)this.exportRegistryReview(prior.reset);return;}
    if(action==="reset"){
      if(!prior?.reset?.review||!window.confirm(this.t("reset_confirm")))return;
      this.exportRegistryReview(prior.reset);
    }
    const state={context:this.context,connection:this._hass.connection,user:this._hass.user?.id,busy:true,rows:prior?.rows,selected:new Set()};
    this.registryCleanup=state;this.render();
    const active=()=>this.registryCleanup===state&&this.context===state.context&&state.connection===this._hass?.connection&&state.user===this._hass?.user?.id&&this.tab==="engineering"&&this.current()?.engineering&&!this.projectionUnavailable&&this._hass?.connected!==false;
    try{
      const response=await this._hass.callWS({type:"deltasol/dashboard/registry_cleanup",entry_id:state.context,action,review:prior?.reset?.review||"",confirmed:action==="reset"});
      if(active()){state.reset=response.reset;state.resetResult=response.result;state.noResetResult=action==="reset_status"&&!response.result;if(response.result)state.rows=null;}
    }catch{if(active()){state.error=true;state.reset=null;}}
    finally{state.busy=false;if(active())this.render();}
  }
  registryCleanupView(){
    if(!this.current()?.engineering)return "";
    const state=this.registryCleanup?.context===this.context?this.registryCleanup:null;
    const rows=state?.rows||[];
    const busy=Boolean(state?.busy||this.projectionUnavailable||this._hass?.connected===false);
    const selected=action=>rows.some(row=>(row.action===action||action==="disable"&&row.can_disable)&&state?.selected?.has(row.entity_id));
    const eligible=rows.filter(row=>row.action);
    const allSelected=eligible.length>0&&eligible.every(row=>state.selected.has(row.entity_id));
    return '<section class="card"><details data-disclosure="registry-cleanup"><summary>'+escape(this.t("registry_cleanup"))+'</summary><p class="muted">'+escape(this.t("cleanup_notice"))+'</p><div class="toolbar"><button data-registry-cleanup="preview" '+(busy?"disabled":"")+'>'+escape(this.t("cleanup_review"))+'</button></div>'+this.registryResetView(state,busy)+(state?.error?'<p role="alert">'+escape(this.t("error"))+'</p>':"")+(state?.rows?'<div class="toolbar"><button data-cleanup-select="all" '+(busy||!eligible.length||allSelected?"disabled":"")+'>'+escape(this.t("cleanup_select_all"))+'</button><button data-cleanup-select="none" '+(busy||!state.selected.size?"disabled":"")+'>'+escape(this.t("cleanup_deselect_all"))+'</button></div><div style="overflow:auto"><table><tbody>'+rows.map(row=>'<tr><td>'+(row.action?'<input type="checkbox" data-cleanup-entity="'+escape(row.entity_id)+'" aria-label="'+escape(row.entity_id)+'" '+(state.selected.has(row.entity_id)?"checked":"")+' '+(busy?"disabled":"")+'>':"")+'</td><td>'+escape(row.name)+'<div class="muted">'+escape(row.entity_id)+'</div></td><td>'+escape(this.t("cleanup_"+row.reason))+((row.references||[]).length?'<div class="muted">'+escape(this.t("cleanup_references"))+': '+escape(row.references.join(", "))+'</div>':"")+'</td></tr>').join("")+'</tbody></table></div>'+(rows.length?'':'<p>'+escape(this.t("none"))+'</p>')+'<div class="toolbar"><button data-registry-cleanup="hide" '+(busy||!selected("hide")?"disabled":"")+'>'+escape(this.t("cleanup_hide"))+'</button><button data-registry-cleanup="restore" '+(busy||!selected("restore")?"disabled":"")+'>'+escape(this.t("cleanup_restore"))+'</button><button data-registry-cleanup="disable" '+(busy||!selected("disable")?"disabled":"")+'>'+escape(this.t("cleanup_disable"))+'</button><button data-registry-cleanup="enable" '+(busy||!selected("enable")?"disabled":"")+'>'+escape(this.t("cleanup_enable"))+'</button></div>':"")+'</details></section>';
  }
  selectRegistryCleanup(all){
    const state=this.registryCleanup;
    if(this.tab!=="engineering"||!this.current()?.engineering||this.projectionUnavailable||this._hass?.connected===false||state?.context!==this.context||state.busy||!state.rows)return;
    state.selected=new Set(all?state.rows.filter(row=>row.action).map(row=>row.entity_id):[]);
    this.render();
  }
  async reviewRegistryCleanup(action){
    if(this.tab!=="engineering"||!this.current()?.engineering||this.projectionUnavailable||this._hass?.connected===false)return;
    const prior=this.registryCleanup?.context===this.context?this.registryCleanup:null;
    if(prior?.busy)return;
    const selection=Object.fromEntries((prior?.rows||[]).filter(row=>(row.action===action||action==="disable"&&row.can_disable)&&prior.selected.has(row.entity_id)).map(row=>[row.entity_id,row.unique_id]));
    if(action!=="preview"&&!Object.keys(selection).length)return;
    const state={context:this.context,connection:this._hass.connection,user:this._hass.user?.id,busy:true,rows:prior?.rows,selected:prior?.selected||new Set()};
    this.registryCleanup=state;this.render();
    const active=()=>this.registryCleanup===state&&this.context===state.context&&state.connection===this._hass?.connection&&state.user===this._hass?.user?.id&&this.tab==="engineering"&&this.current()?.engineering&&!this.projectionUnavailable&&this._hass?.connected!==false;
    try{
      const response=await this._hass.callWS({type:"deltasol/dashboard/registry_cleanup",entry_id:state.context,action,selection});
      if(active()){
        state.rows=response.candidates;state.selected=new Set();
      }
    }catch{if(active()){state.error=true;state.rows=null;state.selected=new Set();}}
    finally{state.busy=false;if(active())this.render();}
  }
  engineeringPage(){
    const objects=this.objectsForTab("engineering").map(asset=>'<option value="'+escape(asset.id)+'" '+(this.object===asset.id?"selected":"")+'>'+escape(this.objectTitle(asset))+'</option>').join("");
    return '<h1>'+escape(this.t("engineering"))+'</h1>'+this.summary()+this.engineeringDiscovery()+this.functionalInventory()+'<div class="toolbar"><select id="object" aria-label="'+escape(this.t("choose"))+'"><option value="">'+escape(this.t("all"))+'</option>'+objects+'</select></div>'+this.mappingInventory()+this.registryCleanupView()+this.engineeringView()+this.configurationCapture();
  }
  pageView(){
    switch(this.tab){
      case "devices":return this.devicesView();
      case "settings":return this.settingsView();
      case "engineering":return this.engineeringPage();
      case "diagnostics":return '<h1>'+escape(this.t("diagnostics"))+'</h1>'+this.summary()+this.diagnosticsView();
      default:return this.overviewView();
    }
  }
  measurementRows(asset,rows){
    // Group different native measurements of a proven physical terminal,
    // without merging entities, values, names or permission boundaries.
    if(this.category(asset)!=="physical")return rows.map(row=>this.detail(row,false)).join("");
    const ports=new Map(),ordinary=[];
    for(const row of rows){
      if(!row.input_port){ordinary.push(row);continue;}
      if(!ports.has(row.input_port))ports.set(row.input_port,[]);
      ports.get(row.input_port).push(row);
    }
    return [...ports].sort(([a],[b])=>a.localeCompare(b,undefined,{numeric:true})).map(([port,items])=>'<section class="relay-group" data-input-port="'+escape(port)+'"><h3>'+escape(port.split("/").at(-1))+'</h3>'+items.map(row=>this.detail(row,false)).join("")+'</section>').join("")+ordinary.map(row=>this.detail(row,false)).join("");
  }
  outputRows(rows,editable=true,reservedOutputs=[]){
    const groups=new Map();
    for(const row of rows){
      const number=row.output_number;
      if(!groups.has(number))groups.set(number,[]);
      groups.get(number).push(row);
    }
    return [...groups].sort(([a],[b])=>(a||0)-(b||0)).map(([number,items])=>{
      const canEdit=editable&&!reservedOutputs.includes(number);
      const modes=items.filter(row=>row.role==="relay_mode"),speeds=items.filter(row=>row.role==="actual_speed");
      const named=[...speeds,...modes].find(row=>row.renamed);
      const label=(row,kind,peers)=>peers.length===1&&(row===named||!row.renamed)?this.t(kind):this.capabilityLabel(row);
      return '<section class="relay-group"><h3>R'+escape(number??"?")+(named?" · "+escape(this.capabilityLabel(named)):"")+'</h3>'+modes.map(row=>this.detail(row,canEdit,label(row,"relay_mode",modes))).join("")+speeds.map(row=>this.detail(row,false,label(row,"actual_speed",speeds))).join("")+items.filter(row=>!modes.includes(row)&&!speeds.includes(row)).map(row=>this.detail(row,canEdit&&row.depth!=="status")).join("")+(!speeds.length?'<small>'+escape(this.t("actual_unconfirmed"))+'</small>':"")+'</section>';
    }).join("");
  }
  changesView(assetId=this.object){
    if(!this.current()?.settings)return "";
    const rows=(this.current()?.objects||[]).filter(asset=>!assetId||asset.id===assetId).flatMap(asset=>asset.capabilities.filter(row=>row.change).map(row=>({asset,row})));
    if(!rows.length)return "";
    const show=(value,unit)=>value==null?this.t("not_confirmed"):(typeof value==="boolean"?this.optionLabel(value?"On":"Off"):typeof value==="number"?this.formatNumber(value):String(value))+(unit?" "+unit:"");
    return '<section class="card"><h2>'+escape(this.t("changes"))+' ('+rows.length+')</h2>'+rows.map(({asset,row})=>{
      const c=row.change, permitted=this.allowed(row)&&Boolean(c.token);
      return '<div class="line"><div class="grow"><small>'+escape(this.objectTitle(asset))+'</small>'+this.entityLink(row)+'<div>'+escape(this.t("original")+": "+show(c.original,c.original_unit))+' · '+escape(this.t("current_value")+": "+show(c.current,c.current_unit))+'</div><small>'+escape(this.t("previous")+": "+show(c.previous,c.previous_unit))+'</small><div class="'+(c.status==="change_confirmed"?"muted":"warning")+'">'+escape(this.t(c.status))+'</div></div><div class="actions">'+["undo","restore","accept"].filter(action=>action==="accept"||c[action]).map(action=>'<button data-change-action="'+action+'" data-change-entity="'+escape(row.entity_id)+'" '+(permitted?"":"disabled")+'>'+escape(this.t(action))+'</button>').join("")+'</div></div>';
    }).join("")+'</section>';
  }
  async changeSetting(row,action){
    if(!row?.change||!this.allowed(row)||!row.change.token||!this.current()?.settings)return;
    if(action!=="accept"&&!row.change[action])return;
    if(row.change.status!=="change_confirmed"&&!window.confirm(this.t("change_review")))return;
    const pending=this.beginAction(row);
    if(!pending)return;
    let message;
    try{
      const result=await this._hass.callWS({type:"deltasol/dashboard/action",entry_id:pending.context,entity_id:row.entity_id,value:null,change_action:action,change_token:row.change.token});
      message=this.t(result.outcome);
    }catch(error){message=this.t(["action_rejected","action_confirmed_incomplete"].includes(error?.code)?error.code:"action_uncertain");}
    finally{this.finishAction(pending,message);if(this.context===pending.context)await this.load();}
  }
  protocolState(){
    this.protocolTests??=new Map();
    if(!this.protocolTests.has(this.context))this.protocolTests.set(this.context,{script:"ACQUIRE\nGET CHANGESET\nRELEASE",scripts:{native:"ACQUIRE\nGET\nRELEASE"},entity:"",raw:true,address:"0x7112",timeout:1.5,repeats:1,reuse:false,isolate:false,passive:false,confirmed:false,running:false,checking:false,checked:false,statusText:"",result:null,clipboardNotice:""});
    return this.protocolTests.get(this.context);
  }
  protocolMode(raw){
    const state=this.protocolState();
    if(state.running||state.checking||state.raw===raw)return;
    state.scripts[state.raw?"raw":"native"]=state.script;
    state.raw=raw;
    state.script=state.scripts[raw?"raw":"native"];
    state.confirmed=false;
    state.clipboardNotice="";
    this.render();
  }
  protocolView(embedded=false){
    if(!this.current()?.engineering)return "";
    const state=this.protocolState();
    const relays=this.rows().filter(row=>row.role==="relay_mode"&&row.control);
    const disabled=state.running||state.checking?"disabled":"";
    const check=(id,label,checked)=>'<label><input id="'+id+'" type="checkbox" '+(checked?"checked":"")+' '+disabled+'> '+escape(label)+'</label>';
    const output=this.protocolTrace(state.result);
    const ready=state.checked&&!state.running&&!state.checking&&Boolean(state.script.trim())&&(state.raw||Boolean(state.entity&&state.confirmed));
    const target=state.raw
      ? '<label>Controller address <input id="protocol-address" value="'+escape(state.address)+'" '+disabled+'></label>'
      : '<label>Relay <select id="protocol-relay" '+disabled+'><option value="">Select relay</option>'+relays.map(row=>'<option value="'+escape(row.entity_id)+'" '+(state.entity===row.entity_id?"selected":"")+'>'+escape(this.capabilityLabel(row))+' — '+escape(row.entity_id)+'</option>').join("")+'</select></label>'+(relays.length?"":'<span class="muted">No controllable relay available.</span>');
    const help=state.raw
      ? 'ACQUIRE / RELEASE · GET index or GET CHANGESET · LOOKUP hash · SET or SAVE index value · RAW hex [reply command] · WAIT / LISTEN seconds outside a grant. Raw sends each requested datagram once, without automatic readback.'
      : 'ACQUIRE / RELEASE · GET · SET mode · READBACK · EXPECT mode · WAIT seconds outside a grant. Native mode uses the selected relay and existing controller validation.';
    const advanced='<details data-disclosure="protocol-options"><summary>Advanced test options</summary><div class="toolbar"><label>Sequence repetitions <input id="protocol-repeats" type="number" min="1" max="10" value="'+escape(state.repeats)+'" '+disabled+'></label>'+(state.raw?'<label>Response timeout (s) <input type="number" id="protocol-timeout" min="0.1" max="5" step="0.1" value="'+escape(state.timeout)+'" '+disabled+'></label>':"")+'</div><div class="toolbar">'+check("protocol-reuse","Reuse active TCP between grants",state.reuse)+check("protocol-isolate","Isolate HTTP during each step",state.isolate)+check("protocol-passive","Independent passive observer (KM2 only)",state.passive)+'</div><p class="muted">These options apply to this test only. Repetitions repeat the entire sequence.</p></details>';
    const status=state.statusText||(state.running?"Running":state.checked?"Ready":"Checking backend status");
    const result=state.result,summary=result?'<div class="line"><span>Result</span><strong>'+escape(result.status||"unknown")+'</strong></div>'+(Array.isArray(result.steps)?'<div class="line"><span>Recorded steps</span><strong>'+escape(result.steps.length)+'</strong></div>':"")+(result.started_at&&result.finished_at?'<div class="line"><span>Duration</span><strong>'+escape(this.formatNumber((Date.parse(result.finished_at)-Date.parse(result.started_at))/1000))+' s</strong></div>':""):"";
    return (embedded?'<div>':'<section class="card"><h2>VBus Protocol Test</h2>')+'<p class="muted">Engineering only. Real controller commands; normal active grants wait during the test.</p><div class="toolbar"><label>Test mode <select id="protocol-mode" '+disabled+'><option value="raw" '+(state.raw?"selected":"")+'>Raw VBus</option><option value="native" '+(!state.raw?"selected":"")+'>Native relay</option></select></label>'+target+'</div>'+advanced+'<div class="toolbar"><label for="protocol-script" class="grow">Command sequence</label><button data-protocol-clipboard="copy-script">Copy</button><button data-protocol-clipboard="paste" '+disabled+'>Paste</button><button data-protocol-clipboard="clear" '+disabled+'>Clear</button></div><textarea id="protocol-script" rows="8" maxlength="4096" style="width:100%;font-family:monospace" '+disabled+'>'+escape(state.script)+'</textarea><details data-disclosure="protocol-help"><summary>Command reference</summary><p>'+escape(help)+'</p></details><p>Never test mutations on a hot solid-fuel installation. Stop does not undo a completed write.</p><div class="toolbar">'+check("protocol-confirm",state.raw?"Confirm safe installation for mutation commands":"Confirm safe native relay test",state.confirmed)+'</div><div class="toolbar"><button data-protocol-run '+(ready?"":"disabled")+'>Start test</button><button data-protocol-stop '+(!state.running?"disabled":"")+'>Stop test</button><button data-protocol-refresh '+(state.checking?"disabled":"")+'>Retrieve status / result</button></div><p role="status">'+escape(status)+'</p>'+summary+'<div class="toolbar"><label for="protocol-output" class="grow">RX / TX response trace</label><button data-protocol-clipboard="copy-output" '+(!state.result?"disabled":"")+'>Copy</button><button data-protocol-export '+(!state.result?"disabled":"")+'>Export JSON</button></div><p role="status">'+escape(state.clipboardNotice||"")+'</p>'+(state.result?'<textarea id="protocol-output" rows="12" readonly style="width:100%;font-family:monospace">'+escape(output)+'</textarea>':'<p class="muted">No result retrieved.</p>')+(embedded?"</div>":"</section>");
  }
  protocolTrace(result){
    return result?JSON.stringify(result,null,2):"";
  }
  protocolError(error,status="failed"){
    // HA may reject with a structured error instead of an Error instance.
    const detail=error&&typeof error==="object"?{...error}:error;
    if(error instanceof Error){detail.name=error.name;detail.message=error.message;}
    return {status,error:detail};
  }
  async protocolClipboard(action,clipboard=globalThis.navigator?.clipboard){
    const state=this.protocolState(),entry=this.context;
    if(!this.current()?.engineering)return;
    const input=()=>this.shadowRoot?.querySelector("#protocol-script");
    const output=()=>this.shadowRoot?.querySelector("#protocol-output");
    if((action==="paste"||action==="clear")&&state.running)return;
    if(action==="clear"){
      state.script="";state.confirmed=false;state.clipboardNotice="Commands cleared.";this.render();input()?.focus();return;
    }
    try{
      if(action==="paste"){
        if(!clipboard?.readText)throw new Error("Clipboard unavailable");
        const value=await clipboard.readText();
        if(this.context!==entry||state.running)return;
        if(value.length>4096){state.clipboardNotice="Clipboard exceeds 4096 characters.";this.render();return;}
        state.script=value;state.confirmed=false;state.clipboardNotice="Commands pasted.";this.render();input()?.focus();
      }else{
        const value=action==="copy-script"?state.script:this.protocolTrace(state.result);
        if(!clipboard?.writeText)throw new Error("Clipboard unavailable");
        await clipboard.writeText(value);
        state.clipboardNotice="Copied.";
        if(this.context===entry)this.render();
      }
    }catch{
      if(this.context!==entry)return;
      state.clipboardNotice=action==="paste"?"Use the browser Paste command in the selected input.":"Text selected. Use the browser Copy command.";
      this.render();
      const field=action==="paste"||action==="copy-script"?input():output();
      field?.focus();field?.select();
    }
  }
  async protocolRefresh(poll=false){
    const state=this.protocolState(),entry=this.context;
    if(!this.current()?.engineering||state.checking)return;
    const request={type:"deltasol/dashboard/protocol_test",entry_id:entry};
    const render=()=>{if(this.context===entry)this.render();};
    state.checking=true;state.checked=true;render();
    try{
      while(true){
        const status=await this._hass.callWS({...request,operation:"status"});
        state.checked=true;
        state.running=["running","busy"].includes(status.status);
        if(state.running){
          state.statusText=status.status==="busy"?"Another administrator owns the active test.":"Running on Home Assistant — "+status.step_count+" steps started";
          render();
          if(!poll||status.status==="busy"||this.context!==entry||!this.isConnected||this.tab!=="diagnostics"||!this.current()?.engineering)break;
          await new Promise(resolve=>setTimeout(resolve,1000));
          continue;
        }
        if(status.status==="idle"){
          state.result=null;state.statusText="Ready";break;
        }
        const result={...status.result,steps:[]};
        for(let step=0;step<status.step_count;step++){
          result.steps.push(await this._hass.callWS({...request,operation:"evidence",run_id:status.run_id,step}));
        }
        if(status.has_passive_final)result.passive_final=await this._hass.callWS({...request,operation:"evidence",run_id:status.run_id,step:-1});
        state.result=result;state.statusText=result.status;break;
      }
    }catch(error){
      // A transport failure says nothing about the retained backend outcome.
      state.running=true;
      state.statusText="Result not retrieved — reconnect and retrieve status. Do not repeat an uncertain command.";
      if(!state.result)state.result=this.protocolError(error,"result_unavailable");
    }finally{state.checking=false;render();}
  }
  async protocolAction(stop=false){
    const state=this.protocolState(),entry=this.context;
    if(!this.current()?.engineering)return;
    if(stop){
      try{
        await this._hass.callWS({type:"deltasol/dashboard/protocol_test",entry_id:entry,operation:"stop"});
        await this.protocolRefresh();
      }catch(error){
        state.statusText="Stop request not confirmed — retrieve status.";
        if(!state.result)state.result=this.protocolError(error,"stop_request_failed");
        if(this.context===entry)this.render();
      }
      return;
    }
    if(state.running||state.checking||!state.checked||!state.script.trim()||(!state.raw&&(!state.entity||!state.confirmed)))return;
    state.running=true;state.checked=false;state.result=null;state.statusText="Submitting test";this.render();
    try{
      await this._hass.callWS({type:"deltasol/dashboard/protocol_test",entry_id:entry,operation:"run",entity_id:state.entity,raw:state.raw,address:state.address,timeout:Number(state.timeout),script:state.script,repeats:Number(state.repeats),reuse:state.reuse,isolate_http:state.isolate,passive:state.passive,confirmed:state.confirmed});
      if(this.context===entry)await this.protocolRefresh(true);
    }catch(error){
      const rejected=error?.code==="protocol_test_rejected"||error?.error?.code==="protocol_test_rejected";
      state.running=!rejected;
      state.checked=rejected;
      state.result=this.protocolError(error,rejected?"failed":"admission_unknown");
      state.statusText=rejected?"Test rejected":"Admission not confirmed — retrieve status before starting another test.";
    }finally{state.confirmed=false;if(this.context===entry)this.render();}
  }
  diagnosticsView(){
    const rows=this.rows().filter(row=>row.depth==="diagnostics");
    const value=(raw,unit="")=>raw==null?this.t("not_confirmed"):typeof raw==="number"?this.formatNumber(raw)+unit:typeof raw==="boolean"?this.optionLabel(raw?"On":"Off"):this.t(String(raw))===String(raw)?String(raw).replaceAll("_"," "):this.t(String(raw));
    const line=(label,raw,unit="")=>'<div class="line"><span>'+escape(this.t(label))+'</span><strong>'+escape(value(raw,unit))+'</strong></div>';
    const metric=(attrs,label,key,unit="")=>line(label,attrs[key],unit);
    const timestamp=raw=>raw?new Date(raw).toLocaleString(this.language()):null;
    const dateLine=(label,raw)=>line(label,timestamp(raw));
    const details=(row,body,label="details")=>'<details data-disclosure="'+escape(JSON.stringify(["diagnostics",row.entity_id,label]))+'"><summary>'+escape(this.t(label))+'</summary>'+body+'</details>';
    const rates=a=>metric(a,"Recent error rate","recent_error_rate_percent"," %")+metric(a,"Recent attempts","recent_error_rate_attempts");
    const recovery=[];
    const http=rows.find(row=>row.role==="http_communication");
    const httpAttrs=http&&this.state(http)?.attributes||{};
    const httpCalibration=http?details(http,metric(httpAttrs,"Calibration","timing_status")+metric(httpAttrs,"Last calibration result","last_recalibration_result")+dateLine("Last recalibration",httpAttrs.last_recalibration_at)+dateLine("Last verified profile",httpAttrs.last_verified_at)+dateLine("Next recalibration",httpAttrs.next_recalibration_at),"HTTP Communication"):"";
    const hasPerformance=rows.some(row=>row.role==="vbus_performance"&&row.kind!=="button");
    const rateDetails=a=>metric(a,"Error rate","error_rate_percent"," %")+metric(a,"Completed attempts","error_rate_attempts")+metric(a,"Recent failures","recent_error_rate_failures")+dateLine("Recent window start",a.recent_error_rate_from)+dateLine("Recent window end",a.recent_error_rate_to);
    const stageTable=report=>{
      if(!report)return '<p class="muted">'+escape(this.t("not_confirmed"))+'</p>';
      return line("Release",report.release_version)+line("Finished",report.finished_at)+line("Result",report.status)+line("Stop reason",report.reason)+line("Maximum verified batch",report.maximum_verified_batch)+'<table><thead><tr><th>'+escape(this.t("Batch"))+'</th><th>'+escape(this.t("Passed / samples"))+'</th><th>'+escape(this.t("Mean (s)"))+'</th><th>'+escape(this.t("Failed sessions"))+'</th><th>'+escape(this.t("Release failures"))+'</th><th>'+escape(this.t("Max stale HTTP fields (before / after)"))+'</th></tr></thead><tbody>'+Object.entries(report.stages||{}).map(([size,s])=>'<tr><td>'+escape(size)+'</td><td>'+escape(s.passed+" / "+s.samples)+'</td><td>'+escape(value(s.mean_seconds))+'</td><td>'+escape(s.failed_sessions)+'</td><td>'+escape(s.release_failures)+'</td><td>'+escape(s.max_http_stale_before==null||s.max_http_stale_after==null?this.t("not_confirmed"):s.max_http_stale_before+" / "+s.max_http_stale_after)+'</td></tr>').join("")+'</tbody></table>';
    };
    const cards='<div class="grid">'+rows.filter(row=>row.kind!=="button").map(row=>{
      const state=this.state(row),a=state?.attributes||{};
      let body=row.role==="vbus_performance"?'<div class="line">'+this.entityLink(row,'<span class="value">'+escape(value(state?.state))+'</span>',this.t("status"))+'</div>':"";
      if(row.role==="http_communication"){
        body+=rates(a)+metric(a,"Effective polling","effective_poll_interval_seconds"," s")+metric(a,"Average response","average_duration_seconds"," s")+metric(a,"Maximum reported packet age","maximum_reported_packet_age_seconds"," s")+metric(a,"Effective packet freshness limit","effective_packet_age_seconds"," s")+metric(a,"Action packet freshness limit","action_packet_age_seconds"," s");
        recovery.push("<h3>"+escape(this.t("HTTP Communication"))+"</h3>"+metric(a,"Last error","last_error")+metric(a,"Recovery reason","recovery_reason"));
        let technical=metric(a,"Previous verified polling","previous_verified_interval_seconds"," s")+[["Minimum polling (0 = automatic)","desired_poll_interval_seconds"," s"],["Actual request spacing","last_spacing_seconds"," s"],["Last response","last_duration_seconds"," s"],["Maximum response","maximum_duration_seconds"," s"],["Successful polls","successful_polls"],["Failed polls","failed_polls"],["Last successful poll","last_success_at"],["Reported fields","reported_field_count"],["Relevant fields","relevant_field_count"],["Unobserved module fields","unobserved_module_field_count"],["Cached relevant fields","cached_relevant_field_count"],["Recommended polling","recommended_poll_interval_seconds"," s"],["Recommendation evidence","recommendation_status"],["Comparable normal polling windows","comparable_poll_windows"]].map(([label,key,unit])=>metric(a,label,key,unit)).join("");
        if(a.renewal_evidence)technical+=line("Sampled packets",a.renewal_evidence.compared_packets)+line("Renewed packets",a.renewal_evidence.renewed_packets)+line("Minimum sampled timestamp advance",a.renewal_evidence.minimum_advance_seconds," s")+line("Maximum sampled timestamp advance",a.renewal_evidence.maximum_advance_seconds," s");
        if(Object.keys(a.module_presence||{}).length)technical+='<h3>'+escape(this.t("Module presence"))+'</h3>'+Object.entries(a.module_presence).map(([address,status])=>line(address,status)).join("");
        const gateway=a.gateway_discovery||{};
        if(gateway.status){
          technical+=metric(gateway,"Gateway discovery","status");
          // Static gateway identity and licence inventory belong to Engineering; transport evidence stays here.
          if(Array.isArray(gateway.channels)){
            technical+=line("Reported channels",gateway.channels.length?gateway.channels.join(", "):"none_reported")+metric(gateway,"Channel evidence","channel_evidence")+dateLine("Observed at",gateway.observed_at);
            for(const channel of gateway.channels){
              const evidence=gateway.channel_observations?.[String(channel)];
              technical+=line(this.t("Bus channel")+" "+channel,evidence?.status||"not_confirmed");
              if(evidence)technical+=metric(evidence,"Observed frames","frame_count")+dateLine("Observed at",evidence.observed_at)+(evidence.routes||[]).map(route=>line([route.source_address,route.destination_address,route.protocol,route.command].join(" / "),"traffic_observed")).join("");
            }
          }
        }
        if(Array.isArray(a.native_source_inventory)&&a.native_source_inventory.length){
          technical+='<h3>'+escape(this.t("Native source inventory"))+'</h3>'+a.native_source_inventory.map(source=>line(source.channel+" / "+source.address,source.status)+line("Reported fields",source.reported_fields)+line("Eligible current fields",source.eligible_current_fields)+line("Observed wire routes",source.wire_route_count)+(source.routes||[]).map(route=>line([route.destination_address,route.protocol,route.command].join(" / "),route.status)+line("Eligible current fields",route.eligible_current_fields)+(route.wire_evidence?line("Wire source",route.wire_evidence.source)+dateLine("Observed at",route.wire_evidence.observed_at)+metric(route.wire_evidence,"Receipt age at comparison","receipt_age_at_comparison_seconds"," s"):"")).join("")).join("");
        }
        body+=details(row,rateDetails(a)+technical);
      }else if(row.role==="vbus_communication"){
        body+=rates(a);
        if(a.post_write_recovery||a.last_failure)recovery.push("<h3>"+escape(this.t("VBus Communication"))+"</h3>"+(a.last_failure?line("Last error",a.last_failure.error)+line("Failure phase",a.last_failure.phase)+line("Failure observed",a.last_failure.observed_at):"")+(a.post_write_recovery?line("Post-write recovery",a.post_write_recovery.status)+dateLine("Last write release",a.post_write_recovery.released_at)+dateLine("Renewal completed",a.post_write_recovery.finished_at):""));
        let technical=[["Successful sessions","successful_sessions"],["Failed sessions","failed_sessions"],["TCP connections","tcp_connections"],["Reused connections","reused_connections"],["Reads","read_requests"],["Lookups","lookup_requests"],["Release deadline or confirmation issues","release_failures"],["Release deadline misses","release_deadline_misses"],["Unconfirmed releases","release_unconfirmed_sessions"],["Release recoveries","release_recoveries"],["Resync attempts","read_resync_attempts"],["Last session outcome","last_session_outcome"],["Last session","last_session_finished_at"]].map(([label,key,unit])=>metric(a,label,key,unit)).join("");
        technical+='<h3>'+escape(this.t("Session timings"))+'</h3>'+Object.entries(a.phase_timings||{}).map(([phase,t])=>line(phase,t.average_seconds," s")+ '<small>'+escape(this.t("Maximum"))+': '+escape(value(t.maximum_seconds," s"))+' · '+escape(this.t("Last"))+': '+escape(value(t.last_seconds," s"))+'</small>').join("");
        const timing=a.effective_timing||{},load=timing.communication_load||{};
        body+=metric(load,"Communication load","observed_percent"," %");
        if(timing.connection_retention)body+=metric(timing,"Active TCP","connection_retention");
        else body+=metric(a,"Connection reuse","connection_reuse_percent"," %");
        const passive=a.passive_observation||{};
        if(passive.status){
          body+=metric(passive,"Passive telemetry","status");
          technical+=metric(passive,"Passive source","source")+metric(passive,"Observed packets","packet_count")+metric(passive,"Observed packet routes","route_count")+metric(passive,"Matched fields","matched_field_count")+metric(passive,"Relevant HTTP fields","relevant_http_field_count")+metric(passive,"Equal sampled values","equal_value_count")+metric(passive,"Different sampled values","different_value_count")+metric(passive,"Oldest matched receipt","oldest_matched_receipt_seconds"," s")+metric(passive,"Newest matched receipt","newest_matched_receipt_seconds"," s");
          technical+=metric(passive,"Packet catalogue available","catalogue_available")+metric(passive,"Live sensor authority","live_authority")+metric(passive,"Selected sensor fields","selected_sensor_fields")+metric(passive,"Command authority","command_authority")+metric(passive,"Route evictions","route_evictions")+metric(passive,"Channel evidence","channel_evidence")+line("Observed wire protocols",(passive.observed_wire_protocols||[]).join(", "))+metric(passive,"Receipt renewal","receipt_renewal")+metric(passive,"Newest wire receipt","newest_wire_receipt_seconds"," s");
          if(Array.isArray(passive.topology)&&passive.topology.length){
            technical+='<h3>'+escape(this.t("Passive topology"))+'</h3>'+passive.topology.map(route=>line([route.channel,route.source_address,route.destination_address,route.protocol,route.command].join(" / "),route.device_label||route.device_match)+line("Evidence",route.evidence)+line("Receipt age",route.receipt_age_seconds," s")).join("");
          }
        }
        technical+=metric(load,"Effective communication load","target_percent"," %")+metric(a,"Connection reuse","connection_reuse_percent"," %");
        technical+=metric(load,"Maximum communication load","maximum_percent"," %")+metric(load,"Benchmark communication load","benchmark_percent"," %")+metric(load,"Load observation window","window_seconds"," s")+metric(load,"Own grant time","occupied_seconds"," s")+metric(timing,"Configured operating minimum","operational_minimum_seconds"," s")+metric(timing,"Static parameter refresh","static_refresh_seconds"," s")+metric(timing,"Structural discovery interval","structural_refresh_seconds"," s")+metric(timing,"Performance recalibration","performance_recalibration_days"," d")+metric(timing,"Operating refresh target","operational_target_seconds"," s")+metric(timing,"Coordinator refresh interval","coordinator_refresh_seconds"," s");
        technical+=metric(timing,"Effective cooldown","cooldown_seconds"," s")+metric(timing,"Effective background gap","effective_background_gap_seconds"," s")+(timing.connection_retention==="per_grant"?"":metric(timing,"TCP idle timeout","idle_seconds"," s"))+metric(a,"Effective batch limit","capture_batch_limit");
        body+=details(row,rateDetails(a)+metric(a,"Batch limit source","capture_batch_source")+metric(a,"Measured scalar batch (benchmark only)","measured_scalar_batch")+technical);
      }else if(row.role==="vbus_performance"){
        body+=metric(a,"Last calibration result","last_recalibration_result")+dateLine("Last verified profile",a.last_verified_at);
        const technical=metric(a,"Calibration","commissioning_status")+dateLine("Last recalibration",a.last_recalibration_at)+dateLine("Next recalibration",a.next_due)+metric(a,"Latest attempt applied","last_recalibration_applied")+dateLine("Rejected profile",a.rejected_timing_at)+[["Periodic","periodic"],["Wait reason","wait_reason"],["Active samples","active_sample_count"],["Comparable context","comparable"],["Comparison evidence","comparison_status"]].map(([label,key])=>metric(a,label,key)).join("");
        body+=details(row,technical+'<h3>'+escape(this.t("Latest benchmark"))+'</h3>'+stageTable(a.latest)+'<h3>'+escape(this.t("Previous benchmark"))+'</h3>'+stageTable(a.previous),"Calibration");
        body+=httpCalibration;
        const button=rows.find(item=>item.role==="vbus_performance_test"&&item.kind==="button");
        if(button)body+=this.detail(button,true);
      }
      const label={http_communication:"HTTP Communication",vbus_communication:"VBus Communication",vbus_performance:"performance_calibration"}[row.role];
      const icon={http_communication:"mdi:web",vbus_communication:"mdi:lan",vbus_performance:"mdi:gauge"}[row.role];
      return '<section class="card"><h2>'+(icon?'<ha-icon icon="'+icon+'" aria-hidden="true"></ha-icon> ':"")+this.entityLink(row,"",label?this.t(label):this.capabilityLabel(row))+'</h2>'+body+'</section>';
    }).join("")+'</div>';
    const testButtons=!hasPerformance?rows.filter(row=>row.kind==="button"&&row.role==="vbus_performance_test").map(row=>this.detail(row,true)).join(""):"";
    const fallbackCalibration=!hasPerformance&&(httpCalibration||testButtons)?'<section class="card"><h2>'+this.pageHeading("performance_calibration","mdi:gauge")+'</h2>'+httpCalibration+testButtons+'</section>':"";
    const recoveryCard=recovery.length?'<section class="card"><h2>'+this.pageHeading("recovery_health","mdi:alert-circle-outline")+'</h2>'+recovery.join("")+'</section>':"";
    const advanced=this.current()?.engineering?'<section class="card"><details data-disclosure="advanced-protocol"><summary>'+this.pageHeading("advanced_protocol","mdi:console")+'</summary>'+this.protocolView(true)+'</details></section><section class="card"><button data-export '+(this.exportRequest?"disabled":"")+'>'+this.pageHeading("export","mdi:file-download-outline")+'</button></section>':"";
    return cards+fallbackCalibration+recoveryCard+advanced;
  }
  technicalDetails(rows,asset){
    const deferred=row=>row.role==="module_command"||this.status(row)==="module_not_observed"||this.status(row)==="input_unconfirmed"&&!row.renamed;
    const groups=new Map();
    for(const row of rows.filter(deferred)){
      const reason=this.status(row)==="module_not_observed"?"module_not_observed":this.status(row)==="input_unconfirmed"?"input_unconfirmed":"native_evidence";
      if(!groups.has(reason))groups.set(reason,[]);
      groups.get(reason).push(row);
    }
    return rows.filter(row=>!deferred(row)).map(row=>this.detail(row,row.depth!=="status",undefined,true)).join("")+
      [...groups].map(([reason,items])=>'<details data-disclosure="'+escape(JSON.stringify(["technical",asset.id,reason]))+'"><summary>'+escape(this.t(reason))+' ('+items.length+')</summary>'+items.map(row=>this.detail(row,false,undefined,true)).join("")+'</details>').join("");
  }
  updateObservationLabels(){
    if(!this.shadowRoot)return;
    const nodes=this.shadowRoot.querySelectorAll("[data-observation-value],[data-observed]");
    if(!nodes.length)return;
    const rows=new Map(this.rows().map(row=>[row.entity_id,row]));
    for(const node of nodes){
      if(node.dataset.observationValue){
        const row=rows.get(node.dataset.observationValue);
        const text=row?this.value(row,node.dataset.technicalValue==="true"):"";
        if(node.textContent!==text)node.textContent=text;
        continue;
      }
      const row=rows.get(node.dataset.observed);
      const attrs=row?this.state(row)?.attributes:null;
      const stamp=attrs?.observed_at||attrs?.packet_at||row?.last_observed_at||attrs?.["Last Updated"];
      const label=attrs?.observed_at||row?.last_observed_at||attrs?.["Last Updated"]?"last_observed":"packet_time";
      const text=stamp?this.t(label)+": "+new Date(stamp).toLocaleString(this._hass?.language):"";
      if(node.textContent!==text)node.textContent=text;
      node.hidden=!text;
    }
  }
  inventoryContext(){
    // Only the report, selection, filter, page and permitted native links
    // affect this view. Live measurement timestamps do not.
    return JSON.stringify([this.context,this.object,this.query,this.filter,this.page,this.language(),this.pending,this.rows().filter(row=>row.parameter).map(row=>[row.entity_id,row.parameter,row.control,row.availability,this.allowed(row)])]);
  }
  interactionKey(node){
    if(!node)return null;
    if(node.id)return JSON.stringify(["id",node.id]);
    if(node.tagName==="SUMMARY"&&node.parentElement?.dataset.disclosure)return JSON.stringify(["summary",node.parentElement.dataset.disclosure]);
    const fields=Object.entries(node.dataset||{}).sort(([a],[b])=>a.localeCompare(b));
    return fields.length?JSON.stringify([node.tagName,fields]):null;
  }
  editingNativeValue(){
    const focused=this.shadowRoot?.activeElement;
    return Boolean(this.editor||focused?.matches("input,select,textarea")&&!focused.dataset?.input&&!["technical-search","object-search"].includes(focused.id));
  }
  inlineControlContract(node){
    const options=node.tagName==="SELECT"?Array.from(node.options):[];
    const baseline=node.tagName==="SELECT"?(options.find(option=>option.defaultSelected)||options[0])?.value:node.defaultValue;
    const owner=node.closest("[data-device-card]")?.dataset.deviceCard||"";
    return {baseline,signature:JSON.stringify([owner,node.tagName,node.type,baseline,node.min,node.max,node.step,options.map(option=>[option.value,option.disabled,option.defaultSelected])])};
  }
  captureInteraction(root,sameView=true){
    const focused=this.shadowRoot.activeElement;
    const inRoot=focused&&(root===this.shadowRoot||root.contains(focused));
    const navigation=focused?.dataset?.tab!==undefined||["installation","object"].includes(focused?.id);
    const drafts=[];
    if(sameView){
      const controls=Array.from(root.querySelectorAll("[data-input]")).filter(node=>node.dataset?.input&&!node.disabled);
      const counts=new Map();
      for(const node of controls)counts.set(node.dataset.input,(counts.get(node.dataset.input)||0)+1);
      for(const node of controls){
        if(counts.get(node.dataset.input)!==1)continue;
        const {baseline,signature}=this.inlineControlContract(node);
        if(node.value!==baseline)drafts.push({id:node.dataset.input,value:node.value,signature});
      }
    }
    const scroll=sameView?{ancestors:[],inventory:null}:null;
    if(scroll){
      if(root===this.shadowRoot){
        // Home Assistant may scroll a containing element across a shadow root,
        // rather than the browser window. Capture only the existing host chain.
        const owners=new Set();
        for(let node=this;node;node=node.parentElement||node.getRootNode?.()?.host){owners.add(node);}
        if(this.ownerDocument?.scrollingElement)owners.add(this.ownerDocument.scrollingElement);
        for(const node of owners){
          if(Number.isFinite(node.scrollLeft)&&Number.isFinite(node.scrollTop))scroll.ancestors.push([node,[node.scrollLeft,node.scrollTop]]);
        }
      }
      const inventory=root.id==="inventory"?root:root.querySelector?.("#inventory");
      if(inventory)scroll.inventory=[inventory.scrollLeft,inventory.scrollTop];
    }
    return {
      drafts,
      scroll,
      open:new Set(sameView?Array.from(root.querySelectorAll("[data-disclosure]")).filter(node=>node.open).map(node=>node.dataset.disclosure):[]),
      closed:new Set(sameView?Array.from(root.querySelectorAll("[data-disclosure]")).filter(node=>!node.open).map(node=>node.dataset.disclosure):[]),
      focus:inRoot&&(sameView||navigation)?this.interactionKey(focused):null,
      caret:inRoot&&sameView&&["technical-search","object-search"].includes(focused?.id)&&Number.isInteger(focused.selectionStart)?[focused.value,focused.selectionStart,focused.selectionEnd,focused.selectionDirection]:null
    };
  }
  restoreInteraction(root,snapshot){
    for(const node of root.querySelectorAll("[data-disclosure]")){
      if(snapshot.open.has(node.dataset.disclosure))node.open=true;
      else if(snapshot.closed?.has(node.dataset.disclosure))node.open=false;
    }
    if(snapshot.drafts?.length){
      const controls=Array.from(root.querySelectorAll("[data-input]")).filter(node=>node.dataset?.input);
      for(const draft of snapshot.drafts){
        const matches=controls.filter(node=>node.dataset.input===draft.id);
        if(matches.length!==1||matches[0].disabled)continue;
        const node=matches[0];
        if(this.inlineControlContract(node).signature===draft.signature)node.value=draft.value;
      }
    }
    if(snapshot.focus){
      const matches=Array.from(root.querySelectorAll("button,input,select,textarea,summary")).filter(node=>this.interactionKey(node)===snapshot.focus&&!node.disabled);
      if(matches.length===1){
        const node=matches[0];node.focus({preventScroll:true});
        if(snapshot.caret&&node.value===snapshot.caret[0])node.setSelectionRange?.(...snapshot.caret.slice(1));
      }
    }
    // Restore after disclosure and focus changes, even when no field is focused.
    // Explicit navigation has no scroll snapshot and retains its own behavior.
    if(snapshot.scroll){
      const restore=(node,[left,top])=>{
        if(node&&node.isConnected!==false&&(node.scrollLeft!==left||node.scrollTop!==top))node.scrollTo({left,top,behavior:"instant"});
      };
      if(snapshot.scroll.inventory)restore(root.id==="inventory"?root:root.querySelector?.("#inventory"),snapshot.scroll.inventory);
      for(const [node,position] of snapshot.scroll.ancestors)restore(node,position);
    }
  }
  scheduleRender(){
    // Native measurement text stays immediate, even in a hidden/throttled tab.
    this.updateObservationLabels();
    if(this.renderQueued)return;
    if(!globalThis.requestAnimationFrame){this.render();return;}
    this.renderQueued=true;
    globalThis.requestAnimationFrame(()=>{
      if(!this.renderQueued)return;
      this.renderQueued=false;
      if(this.isConnected)this.render();
    });
  }
  render(){
    this.renderQueued=false;
    if(!this.shadowRoot)return;
    const view=this.renderViewKey();
    const sameView=this.renderedView===view;
    const installation=this.current(),tabs=this.tabs();
    const options=this.installations.map(item=>'<option value="'+escape(item.id)+'" '+(item.id===this.context?"selected":"")+'>'+escape(item.name)+'</option>').join("");
    const connectionNotice=this.projectionUnavailable?'<p role="alert" class="warning">'+escape(this.t(this._hass?.connected===false?"dashboard_reconnecting":"dashboard_unavailable"))+'</p>':"";
    const content=this.projectionUnavailable?connectionNotice+(installation?'<div inert aria-label="'+escape(this.t("dashboard_unavailable"))+'">'+this.pageView()+'</div>':""):!this.loaded?'<p>'+escape(this.t("loading"))+'</p>':!installation?'<p>'+escape(this.t("empty"))+'</p>':this.pageView();
    const markup='<style>'+style+'</style><main><header>'+(!this._hass?.kioskMode?'<button type="button" class="ha-menu" data-ha-menu aria-label="'+escape(this.t("ha_menu"))+'" title="'+escape(this.t("ha_menu"))+'"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m15 6-6 6 6 6"/></svg></button>':"")+(this.brandUrl?'<img class="brand" alt="RESOL" src="'+escape(this.brandUrl)+'">':'<span class="brand-fallback">RESOL</span>')+'<span class="grow"></span><select id="installation" aria-label="'+escape(this.t("installation"))+'">'+options+'</select><button data-refresh>'+escape(this.t("refresh"))+'</button></header><nav aria-label="'+escape(this.t("navigation"))+'">'+tabs.map(tab=>'<button data-tab="'+tab+'" class="'+(this.tab===tab?"active":"")+'" aria-current="'+(this.tab===tab?"page":"false")+'">'+escape(this.t(tab))+'</button>').join("")+'</nav><div role="status" aria-live="polite" class="notice">'+escape(this.feedback())+'</div>'+content+(this.editor&&this.tab!=="devices"&&!this.projectionUnavailable?this.editorView():"")+'</main>';
    // Native read-only measurement text can change without replacing an editor.
    // Warnings, controls and permissions stay in the rendered structure.
    const structure=markup.replace(/(<span class="value" data-observation-value="[^"]*"(?: data-technical-value="true")?>)[^<]*(<\/span>)/g,"$1$2");
    if(this.renderedMarkup===structure&&sameView){
      this.updateObservationLabels();
      if(this.tab==="engineering")this.renderInventory();
      return;
    }
    const oldInventory=this.tab==="engineering"?this.shadowRoot.querySelector("#inventory"):null;
    const retainInventory=oldInventory&&this.inventoryReport===this.report&&this.inventoryRenderContext===this.inventoryContext();
    const interaction=this.captureInteraction(this.shadowRoot,sameView);
    // Keep navigation and the gateway selector mounted while live state
    // changes. Replacing a pressed navigation button can swallow its click.
    const bodyStart=markup.indexOf('<div role="status" aria-live="polite" class="notice">');
    const shell=markup.slice(0,bodyStart);
    const body=markup.slice(bodyStart,-7);
    const mountedBody=this.shadowRoot.querySelector("[data-dashboard-body]");
    if(mountedBody&&this.renderedShell===shell){mountedBody.innerHTML=body;}
    else{this.shadowRoot.innerHTML=shell+'<div data-dashboard-body>'+body+'</div></main>';}
    this.renderedShell=shell;
    this.renderedMarkup=structure;
    this.renderedView=view;
    if(retainInventory)this.shadowRoot.querySelector("#inventory")?.replaceWith(oldInventory);
    this.updateObservationLabels();
    if(this.tab==="engineering")this.renderInventory();
    this.restoreInteraction(this.shadowRoot,interaction);
  }
  async engineering(){
    if(!this.current()?.engineering||this.projectionUnavailable||this._hass.connected===false)return;
    const request={id:this.context,connection:this._hass.connection,user:this._hass.user?.id};
    this.engineeringRequest=request;
    this.render();
    const active=()=>this.engineeringRequest===request&&this.context===request.id&&this.tab==="engineering"&&this.current()?.engineering&&!this.projectionUnavailable&&this._hass.connected!==false&&this._hass.connection===request.connection&&this._hass.user?.id===request.user;
    try{
      const payload=await this._hass.callWS({type:"deltasol/dashboard/engineering",entry_id:request.id});
      if(!active())return;
      const report=await this.decodeEngineeringReport(payload);
      if(active()){this.report=report;request.complete=true;}
    }catch{
      if(active())request.failed=true;
    }
    if(active())this.render();
  }
  async backup(file){
    if(!this.current()?.engineering||this.backupRequest||this.projectionUnavailable||this._hass.connected===false)return;
    const request={id:this.context,connection:this._hass.connection,user:this._hass.user?.id};
    this.backupRequest=request;
    const active=()=>this.backupRequest===request&&this.context===request.id&&this.tab==="engineering"&&this.current()?.engineering&&!this.projectionUnavailable&&this._hass.connected!==false&&this._hass.connection===request.connection&&this._hass.user?.id===request.user;
    this.notice=this.t("backup_running");this.render();
    try{
      const message={type:"deltasol/dashboard/backup",entry_id:request.id};
      if(file){
        if(!file.size||file.size>2*1024*1024)throw new Error("SET length");
        const bytes=new Uint8Array(await file.arrayBuffer());
        let binary="";
        for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));
        message.native_set=btoa(binary);
      }
      if(!active())return;
      const result=await this.decodeEngineeringReport(await this._hass.callWS(message));
      if(!active())return;
      const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:"application/json"}));
      const link=document.createElement("a");link.href=url;
      link.download=file?"resol-set-comparison.json":"resol-configuration-snapshot.json";
      link.click();setTimeout(()=>URL.revokeObjectURL(url),0);
      const counts=result.comparison?.counts||{};
      this.notice=file?this.t("backup_compare_done")+" "+(counts.changed||0)+" / "+(counts.not_observed||0):this.t("backup_done")+" "+result.observed_words+" / "+result.required_words;
    }catch{if(active())this.notice=this.t("backup_error");}
    finally{const visible=active();if(this.backupRequest===request)this.backupRequest=null;if(visible)this.render();}
  }
  async decodeEngineeringReport(payload){
    if(payload.encoding!=="gzip+base64")return payload;
    const bytes=Uint8Array.from(atob(payload.data),char=>char.charCodeAt(0));
    const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
    return new Response(stream).json();
  }
  engineeringRow(row,report=this.report){
    if(!row||row.metadata_ref===undefined)return row;
    const {metadata_ref,...rest}=row;
    const [scalar,refs]=report.metadata_pool[metadata_ref];
    const metadata={...scalar};
    for(const [key,index] of Object.entries(refs))metadata[key]=report.metadata_values[index];
    return {...rest,metadata};
  }
  engineeringExport(source=this.report){
    const {metadata_pool,metadata_values,...report}=source;
    const expand=rows=>Object.fromEntries(Object.entries(rows).map(([key,row])=>[key,this.engineeringRow(row,source)]));
    if(report.reference_inventory)report.reference_inventory=expand(report.reference_inventory);
    if(report.configuration_discovery?.parameters)report.configuration_discovery={...report.configuration_discovery,parameters:expand(report.configuration_discovery.parameters)};
    return report;
  }
  async exportDiagnostics(){
    if(!this.current()?.engineering||this.projectionUnavailable||this.exportRequest)return;
    const request={id:this.context,connection:this._hass.connection};
    this.exportRequest=request;this.render();
    const active=()=>this.exportRequest===request&&this.context===request.id&&this._hass.connection===request.connection&&this.tab==="diagnostics"&&this.current()?.engineering&&!this.projectionUnavailable;
    try{
      const payload=await this._hass.callWS({type:"deltasol/dashboard/engineering",entry_id:request.id});
      const report=await this.decodeEngineeringReport(payload);
      if(!active())return;
      const url=URL.createObjectURL(new Blob([JSON.stringify(this.engineeringExport(report),null,2)],{type:"application/json"}));
      const link=document.createElement("a");link.href=url;link.download="resol-diagnostics.json";link.click();setTimeout(()=>URL.revokeObjectURL(url),0);
    }catch{if(active())this.notice=this.t("error");}
    finally{const visible=active();if(this.exportRequest===request)this.exportRequest=null;if(visible)this.render();}
  }
  engineeringView(){
    if(!this.report){
      if(this.engineeringRequest?.failed)return '<div class="toolbar"><p class="grow" role="alert">'+escape(this.t("error"))+'</p><button data-report-refresh '+(this.projectionUnavailable?"disabled":"")+'>'+escape(this.t("refresh"))+'</button></div>';
      if(this.engineeringRequest)return '<p>'+escape(this.t("report_loading"))+'</p>';
      return '<section class="card"><div class="toolbar"><h2 class="grow">'+this.pageHeading("parameter_catalogue","mdi:database-outline")+'</h2><button data-report-refresh '+(this.projectionUnavailable?"disabled":"")+'>'+escape(this.t("report_load"))+'</button></div></section>';
    }
    const report=this.report,access=report.parameter_access||{};
    const object=this.current()?.objects.find(asset=>asset.id===this.object);
    const refreshing=this.engineeringRequest&&!this.engineeringRequest.complete&&!this.engineeringRequest.failed;

    return '<section class="card"><div class="toolbar"><h2 class="grow">'+this.pageHeading("parameter_catalogue","mdi:database-outline")+'</h2><button data-report-refresh '+(refreshing||this.projectionUnavailable?"disabled":"")+'>'+escape(this.t("refresh"))+'</button></div><p class="muted">'+escape([access.status,access.reference_profile,access.discovery_changeset].filter(Boolean).join(" · ")||this.t("not_confirmed"))+'</p>'+(this.engineeringRequest?.failed?'<p role="alert" class="warning">'+escape(this.t("error"))+'</p>':"")+(object?'<p>'+escape(this.objectTitle(object))+'</p>':"")+'<div class="toolbar"><input id="technical-search" aria-label="'+escape(this.t("search"))+'" placeholder="'+escape(this.t("search"))+'" value="'+escape(this.query)+'"><select id="technical-filter" aria-label="'+escape(this.t("filter"))+'">'+["all","live","readonly","changes","object"].map(key=>'<option value="'+key+'" '+(this.filter===key?"selected":"")+'>'+escape(this.t(key))+'</option>').join("")+'</select></div><div class="technical" id="inventory"></div></section>';

  }
  configurationCapture(){
    if(!this.current()?.engineering)return "";
    const h=this.current()?.health||{};
    const capture=h.capture;
    const captureButton=this.rows().find(row=>row.kind==="button"&&row.role==="configuration_discovery");
    const captureLabel=capture?.status==="complete"?"capture_restart":!capture?"capture_start":["running","recovering"].includes(capture.status)?(capture.pause_requested?"capture_pause_requested":"capture_pause"):"capture_resume";
    const captureAction=captureButton?'<div class="line"><div class="grow">'+this.entityLink(captureButton)+'</div>'+this.control(captureButton,captureLabel)+'</div>':"";
    const captureProgress=capture?`<div><strong>${escape(this.t("capture"))}</strong><p class="${["recovering","incomplete"].includes(capture.status)?"warning":""}">${escape(this.t(capture.pause_requested?"capture_pause_requested":"capture_"+capture.status))}</p><p>${capture.scanned} / ${capture.total}</p>${capture.total?`<progress max="${capture.total}" value="${capture.scanned}"></progress>`:""}${capture.error?`<p class="warning">${escape(capture.error)}</p>`:""}${capture.retry_count?`<p>${escape(this.t("capture_retries"))}: ${capture.retry_count}</p>`:""}${capture.retry_in_seconds!=null?`<p>${escape(this.t("capture_retry_delay"))}: ${capture.retry_in_seconds}</p>`:""}</div>`:"";
    const discovery=this.report?.configuration_discovery||{},comparison=discovery.comparison||{};
    const changes=Object.keys(comparison.changes||{}).length;
    const compare=this.report?'<div><h3>'+escape(this.t("comparison"))+'</h3><p>'+escape(this.t(comparison.status||"not_confirmed"))+' · '+changes+' '+escape(this.t("changes"))+'</p></div>':"";
    const fallback=!capture&&this.report?'<div><strong>'+escape(this.t("capture"))+'</strong><p>'+escape(this.t(discovery.status||"unknown"))+'</p><p>'+escape(discovery.finished_at||discovery.started_at||"")+'</p></div>':"";
    const actions='<div class="toolbar"><button data-backup-download '+(this.backupRequest||this.projectionUnavailable?"disabled":"")+'>'+escape(this.t("backup_download"))+'</button><button data-backup-compare '+(this.backupRequest||this.projectionUnavailable?"disabled":"")+'>'+escape(this.t("backup_compare"))+'</button><input id="native-set" type="file" accept=".set" hidden></div><p class="muted">'+escape(this.t("backup_notice"))+'</p>';
    return '<section class="card"><h2>'+this.pageHeading("configuration_capture","mdi:archive-outline")+'</h2><div class="grid">'+captureProgress+fallback+compare+'</div>'+captureAction+actions+'</section>';
  }
  inventoryEntries(){
    const discovery=this.report?.configuration_discovery||{}, live=this.report?.configuration_controls||{}, contracts=this.report?.operational_contracts||{}, reference=this.report?.reference_inventory||{}, history=discovery.parameters||{}, changes=discovery.comparison?.changes||{};
    const objects=this.current()?.objects||[];
    const selected=new Set((objects.find(asset=>asset.id===this.object)?.capabilities||[]).map(row=>row.parameter).filter(Boolean));
    const entityLinks=new Map(objects.flatMap(asset=>asset.capabilities.filter(row=>row.parameter).map(row=>[row.parameter,{asset,row}])));
    const relays=Object.fromEntries(Object.values(this.report?.parameter_access?.relays||{}).map(row=>[row.parameter,row]));
    const liveRows={...relays,...live};
    const rows=[];
    for(const key of new Set([...Object.keys(history),...Object.keys(contracts),...Object.keys(liveRows),...Object.keys(reference)])){
      const current=liveRows[key];
      const row={label:contracts[key]?.label||key,live:current,capture:history[key],contract:contracts[key],reference:reference[key],change:changes[key]};
      row.liveVerified=current?.status==="supported"&&(current.write_access==="profile_verified"||Array.isArray(current.writable_options)&&current.writable_options.length>0);
      row.reason=row.liveVerified?"live_verified":current&&current.status!=="supported"?current.status:row.reference?.write_access_reason||row.capture?.write_access_reason||"not_confirmed";
      row.link=entityLinks.get(key)||null;

      if(this.filter==="live"&&row.live?.status!=="supported")continue;
      if(this.filter==="readonly"&&row.liveVerified)continue;
      if(this.filter==="changes"&&!row.change)continue;
      if(this.filter==="object"&&!selected.has(key))continue;
      if(!(key+" "+row.label+" "+(row.capture?.reference_index??row.reference?.reference_index??"")).toLowerCase().includes((this.query||"").toLowerCase()))continue;
      rows.push([key,row]);
    }
    return rows;
  }
  inventoryEvidence(row){
    const live=row.live,capture=row.capture,reference=row.reference;
    const value=live?.status==="supported"?(live.value??live.mode):null;
    const historic=capture?.decoded_value??capture?.raw_value??capture?.last_observation?.raw_value;
    const index=reference?.reference_index??capture?.reference_index;
    const show=value=>value==null?this.t("not_confirmed"):typeof value==="object"?JSON.stringify(value):String(value);
    return '<div><strong>'+escape(this.t("live"))+':</strong> '+escape(show(value))+'</div><small>'+escape(this.t(row.reason))+'</small>'+(historic!=null?'<div class="muted">'+escape(this.t("capture"))+': '+escape(show(historic))+'</div>':"")+(index!=null?'<small>'+escape(this.t("native_index")+": "+index)+'</small>':"");
  }
  inventoryDetails(row,key=""){
    const variants=row.contract?.variants||[];
    const link=row.link;
    const safeControl=link&&row.liveVerified&&this.allowed(link.row);
    const navigation=link?'<div class="line"><div class="grow">'+this.entityLink(link.row,'<span class="value">'+escape(this.value(link.row))+'</span>')+'<small>'+escape(this.objectTitle(link.asset))+(safeControl?"":' · '+escape(this.t("not_writable")))+'</small></div><button data-parameter-entity="'+escape(link.row.entity_id)+'">'+escape(this.t("open_native_control"))+'</button></div>':row.liveVerified?'<p class="muted">'+escape(this.t("entity_not_exposed"))+'</p>':"";
    return navigation+variants.map((variant,index)=>'<details data-disclosure="'+escape(JSON.stringify(["variant",key,index,variant.kind,variant.storage_action]))+'"><summary>'+escape(variant.kind+' · '+variant.storage_action)+'</summary>'+(variant.limits?'<p>'+escape(this.t("range_limits")+": "+variant.limits[0]+" – "+variant.limits[1]+(variant.unit?" "+variant.unit:"")+" · "+this.t("increment")+" "+variant.limits[2])+'</p>':"")+(variant.options?.length?'<p>'+escape(variant.options.join(", "))+'</p>':"")+(variant.relative_constraints?.length?'<p>'+escape(this.t("relative_conditions"))+'</p><ul>'+variant.relative_constraints.map(rule=>'<li>'+escape(rule.parameter+" · "+rule.operation)+'</li>').join("")+'</ul>':"")+(variant.prerequisites?.length?'<p>'+escape(this.t("prerequisites"))+'</p><ul>'+variant.prerequisites.map(rule=>'<li>'+escape(rule.parameter+" · "+rule.reference_index)+'</li>').join("")+'</ul>':"")+'<p class="muted">'+escape(this.t("live_recheck"))+'</p></details>').join("")+'<details data-disclosure="'+escape(JSON.stringify(["inventory_source",key]))+'"><summary>'+escape(this.t("source"))+'</summary><pre>'+escape(JSON.stringify({...row,reference:this.engineeringRow(row.reference),capture:this.engineeringRow(row.capture),link:link?{object_id:link.asset.id,entity_id:link.row.entity_id}:null},null,2))+'</pre></details>';
  }
  renderInventory(){
    const host=this.shadowRoot.querySelector("#inventory");
    if(!host)return;
    const context=this.inventoryContext();
    if(this.inventoryHost===host&&this.inventoryReport===this.report&&this.inventoryRenderContext===context)return;
    const entries=this.inventoryEntries(), size=50;
    const pages=Math.max(1,Math.ceil(entries.length/size));
    this.page=Math.min(this.page||0,pages-1);
    const visible=entries.slice(this.page*size,(this.page+1)*size);
    const interaction=this.captureInteraction(host,this.inventoryHost===host&&(this.inventoryReport===this.report||this.inventoryRenderContext===context));
    this.inventoryHost=host;
    this.inventoryReport=this.report;
    this.inventoryRenderContext=this.inventoryContext();
    host.innerHTML=entries.length?'<div class="toolbar"><span>'+entries.length+' · '+(this.page+1)+' / '+pages+'</span><button data-page="-1" '+(!this.page?"disabled":"")+'>'+escape(this.t("back"))+'</button><button data-page="1" '+(this.page+1>=pages?"disabled":"")+'>'+escape(this.t("next"))+'</button></div><table><thead><tr><th>'+escape(this.t("inventory"))+'</th><th>'+escape(this.t("status"))+'</th><th>'+escape(this.t("details"))+'</th></tr></thead><tbody>'+visible.map(([key,row])=>'<tr><td>'+escape(row.label)+'<br><small>'+escape(key)+'</small></td><td>'+this.inventoryEvidence(row)+'</td><td><details data-disclosure="'+escape(JSON.stringify(["inventory",key]))+'"><summary>'+escape(this.t("details"))+'</summary>'+this.inventoryDetails(row,key)+'</details></td></tr>').join("")+'</tbody></table>':'<p>'+escape(this.t("none"))+'</p>';
    this.restoreInteraction(host,interaction);
  }
  edit(row,assetId=this.object){
    const observed=this.state(row)?.state;
    if(!this.allowed(row)||!row.schedule||!this.valid(row))return;
    this.editor={id:row.entity_id,assetId,windows:observed?observed.split(",").map(interval=>interval.trim().split("-")):[],review:null};
    this.render();
  }
  editorView(){
    const editor=this.editor,row=this.row(editor.id);
    if(!row)return "";
    return '<section class="card"><h2>'+escape(this.capabilityLabel(row))+'</h2><p>'+escape(this.t("confirm_schedule"))+'</p>'+editor.windows.map((pair,i)=>'<div class="interval"><label>'+escape(this.t("start"))+' <input type="time" step="900" data-window="'+i+'" data-edge="0" value="'+escape(pair[0])+'"></label><label>'+escape(this.t("end"))+' <input type="time" step="900" data-window="'+i+'" data-edge="1" value="'+escape(pair[1])+'"></label><button data-remove="'+i+'">'+escape(this.t("remove"))+'</button></div>').join("")+'<p>'+escape(this.t("shared"))+': '+escape((editor.review?.references||row.shared_references||[]).map(label=>this.weeklyOwnerLabel(label)).join(", ")||this.t("no_refs"))+'</p>'+(editor.review?'<p class="value">'+escape(editor.review.value)+'</p>':"")+'<div class="actions"><button data-add '+(editor.windows.length>=6?"disabled":"")+'>'+escape(this.t("add"))+'</button><button data-preview '+(this.pending?"disabled":"")+'>'+escape(this.t("preview"))+'</button><button data-save class="primary" '+(!editor.review||this.pending?"disabled":"")+'>'+escape(this.t("save"))+'</button><button data-cancel>'+escape(this.t("cancel"))+'</button></div></section>';
  }
  async action(row,value,preview=false){
    if(!row||!this.allowed(row)||row.return_auto_only&&value!=="Auto")return;
    const editor=this.editor,review=row.schedule&&!preview?editor?.review:null;
    const pending=this.beginAction(row,value);
    if(!pending)return;
    let message="";
    try{
      const result=await this._hass.callWS({type:"deltasol/dashboard/action",entry_id:pending.context,entity_id:row.entity_id,value,preview,...(review?{expected:review.expected,references:review.references,reference_token:review.reference_token}:{})});
      const sameEditor=this.context===pending.context&&this.editor===editor;
      if(preview){
        if(sameEditor&&editor&&this.row(row.entity_id)?.control&&editor.windows.map(pair=>pair.join("-")).join(", ")===value){editor.review=result;}
      }else{
        message=this.t(result.outcome)+(result.value==null?"":": "+(typeof result.value==="number"?this.formatNumber(result.value):this.optionLabel(result.value)));
        if(sameEditor&&editor?.id===row.entity_id)this.editor=null;
      }
    }catch(error){
      message=this.t(["action_rejected","action_confirmed_incomplete"].includes(error?.code)?error.code:"action_uncertain");
      if(this.context===pending.context&&this.editor===editor&&editor)editor.review=null;
    }
    finally{this.finishAction(pending,message);}
  }
  inspect(row){
    if(!row||!this.row(row.entity_id))return;
    this.dispatchEvent(new CustomEvent("hass-more-info",{detail:{entityId:row.entity_id},bubbles:true,composed:true}));
  }
  change(event){
    const target=event.target;
    if(target.dataset?.cleanupEntity!==undefined){const state=this.registryCleanup;if(state?.context===this.context&&!state.busy&&!this.projectionUnavailable&&this._hass?.connected!==false&&this.current()?.engineering){if(target.checked)state.selected.add(target.dataset.cleanupEntity);else state.selected.delete(target.dataset.cleanupEntity);this.render();}return;}
    if(target.id==="show-inactive"){this.showInactive=target.checked;this.render();return;}
    if(target.id==="show-unresolved"){this.showUnresolved=target.checked;this.render();return;}
    if(target.id==="protocol-mode"){this.protocolMode(target.value==="raw");return;}
    if(target.id?.startsWith("protocol-")){const state=this.protocolState();const fields={"protocol-relay":"entity","protocol-address":"address","protocol-timeout":"timeout","protocol-repeats":"repeats","protocol-reuse":"reuse","protocol-isolate":"isolate","protocol-passive":"passive","protocol-confirm":"confirmed"};const field=fields[target.id];if(field){state[field]=target.type==="checkbox"?target.checked:target.value;if(field!=="confirmed")state.confirmed=false;this.render();}return;}
    if(target.id==="installation"){this.context=target.value;this.notice="";this.object="";this.networkSelection="";this.objectQuery="";this.objectCategory="all";this.renameObject="";this.editor=null;this.report=null;this.engineeringRequest=null;this.backupRequest=null;this.registryCleanup=null;if(!this.tabs().includes(this.tab))this.tab="overview";this.render();if(this.tab==="diagnostics"&&this.current()?.engineering)this.protocolRefresh(true);}
    if(target.id==="native-set"&&target.files?.[0])this.backup(target.files[0]);
    if(target.id==="object")this.selectObject(target.value);
    if(target.id==="technical-filter"){this.filter=target.value;this.page=0;this.renderInventory();}
    if(target.dataset.window!==undefined&&this.editor){this.editor.windows[Number(target.dataset.window)][Number(target.dataset.edge)]=target.value;this.editor.review=null;this.render();}
  }
  click(event){
    const summary=event.target.closest("summary[data-object-summary]");
    if(summary){event.preventDefault();const card=summary.parentElement;card.open=!card.open;this.object=card.open?summary.dataset.objectSummary:this.object===summary.dataset.objectSummary?"":this.object;this.render();return;}
    const button=event.target.closest("button");if(!button||button.disabled)return;
    const d=button.dataset;
    if(d.haMenu!==undefined){this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:true,composed:true}));return;}
    if(d.inspect){this.inspect(this.row(d.inspect));return;}
    if(d.refresh!==undefined){this.failedSubscription=null;this.subscribeProjection();this.load();if(this.tab==="engineering"&&this.report&&!this.projectionUnavailable&&(!this.engineeringRequest||this.engineeringRequest.complete||this.engineeringRequest.failed))this.engineering();}
    else if(d.tab)this.selectTab(d.tab);
    else if(d.networkObject){this.networkSelection=this.networkSelection===d.networkObject?"":d.networkObject;this.render();}
    else if(d.openObject)this.openObject(d.openObject);
    else if(d.category){this.objectCategory=d.category;this.render();}
    else if(d.renameObject){const asset=this.current()?.objects.find(item=>item.id===d.renameObject);if(asset?.rename_allowed){this.renameObject=asset.id;this.renameDraft=asset.name||"";this.render();}}
    else if(d.renameCancel!==undefined){this.renameObject="";this.render();}
    else if(d.renameSave){const input=this.shadowRoot.querySelector("#rename-input");if(input)this.renameDevice(d.renameSave,input.value);}
    else if(d.parameterEntity){const asset=this.current()?.objects.find(item=>item.capabilities.some(row=>row.entity_id===d.parameterEntity));const row=this.row(d.parameterEntity);if(asset&&row){this.openObject(asset.id);const find=()=>Array.from(this.shadowRoot.querySelectorAll("[data-inspect]")).find(node=>node.dataset.inspect===row.entity_id);let target=find();if(!target){const section=Array.from(this.shadowRoot.querySelectorAll("[data-object-technical]")).find(node=>node.dataset.objectTechnical===asset.id);if(section){section.open=true;this.render();target=find();}}if(target){for(let parent=target.parentElement;parent;parent=parent.parentElement)if(parent.tagName==="DETAILS")parent.open=true;target.scrollIntoView?.({block:"nearest"});target.focus?.({preventScroll:true});}}}
    else if(d.sourceObject)this.openObject(d.sourceObject);
    else if(d.object)this.openObject(d.object);
    else if(d.changeAction){this.changeSetting(this.row(d.changeEntity),d.changeAction);}
    else if(d.edit){this.edit(this.row(d.edit),button.closest("[data-device-card]")?.dataset.deviceCard||this.object);}
    else if(d.action){this.action(this.row(d.action),JSON.parse(d.value));}
    else if(d.apply){
      const inputs=Array.from(button.closest(".entity-row")?.querySelectorAll("[data-input]")||[]).filter(node=>node.dataset.input===d.apply);
      const input=inputs.length===1?inputs[0]:null,row=this.row(d.apply);
      if(input&&!input.disabled&&row&&input.value!==""&&input.reportValidity())this.action(row,row.kind==="number"?Number(input.value):input.value);
    }
    else if(d.add!==undefined&&this.editor){this.editor.windows.push(["08:00","09:00"]);this.editor.review=null;this.render();}
    else if(d.remove!==undefined&&this.editor){this.editor.windows.splice(Number(d.remove),1);this.editor.review=null;this.render();}
    else if(d.cancel!==undefined){this.editor=null;this.render();}
    else if(d.preview!==undefined&&this.editor){this.action(this.row(this.editor.id),this.editor.windows.map(pair=>pair.join("-")).join(", "),true);}
    else if(d.save!==undefined&&this.editor?.review){this.action(this.row(this.editor.id),this.editor.review.value);}
    else if(d.reportRefresh!==undefined){this.engineering();}
    else if(d.protocolClipboard!==undefined){this.protocolClipboard(d.protocolClipboard);}
    else if(d.protocolRun!==undefined){this.protocolAction();}
    else if(d.protocolStop!==undefined){this.protocolAction(true);}
    else if(d.protocolRefresh!==undefined){this.protocolRefresh(true);}
    else if(d.protocolExport!==undefined){const result=this.protocolState().result;if(result){const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:"application/json"}));const a=document.createElement("a");a.href=url;a.download="resol-protocol-test.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),0);}}
    else if(d.cleanupSelect!==undefined){this.selectRegistryCleanup(d.cleanupSelect==="all");}
    else if(d.registryReset!==undefined){this.reviewRegistryReset(d.registryReset);}
    else if(d.registryCleanup!==undefined){this.reviewRegistryCleanup(d.registryCleanup);}
    else if(d.backupDownload!==undefined){this.backup();}
    else if(d.backupCompare!==undefined){this.shadowRoot.querySelector("#native-set")?.click();}
    else if(d.page!==undefined){this.page+=Number(d.page);this.renderInventory();}
    else if(d.export!==undefined&&this.tab==="diagnostics"){this.exportDiagnostics();}
  }
}
if(!customElements.get("deltasol-dashboard"))customElements.define("deltasol-dashboard",ResolDashboard);
