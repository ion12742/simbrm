# Pièges connus

Ce qui n'a pas marché, ou n'aurait pas marché, et ce que fait le code à la place.
English version: [PITFALLS.md](PITFALLS.md).

## 1. YAML lit `010` comme 8

- Essai : positions (rangée, colonne) des touches du panneau écrites avec un zéro devant, pour les aligner.
- Résultat : la touche se plaçait au mauvais endroit, sans aucune erreur.
- Pourquoi : YAML 1.1 (PyYAML `safe_load`) lit `010` comme un nombre octal, donc 8, un entier valide.
- À faire : écrire les nombres sans zéro devant.
- Voir : `src/simbrm/machines/brm_pro_1300/panel.yaml` (commentaire de tête).

## 2. Temps de découpe surestimé sur les courbes

- Essai : un profil de vitesse trapézoïdal par segment, qui part de la vitesse de départ `v0` du profil et y revient.
- Résultat : le temps calculé est trop long sur les courbes faites de petits segments : cercle de 30 mm ×1,76 à 60 mm/s, ×8,8 à 300 mm/s.
- Pourquoi : la tête ralentit jusqu'à `v0` à la fin de chaque segment ; le vrai contrôleur enchaîne sans doute les segments d'une courbe sans s'arrêter.
- À faire : une vitesse de jonction entre segments, selon l'angle. Pas encore faite : c'est encore une limite connue.
- Voir : `src/simbrm/core/motion.py` (docstring du module), `tests/test_motion.py::test_square_total_time` (fixe le modèle par segment).

## 3. Clé d'embrouillage 0x13 au lieu de 0x88

- Essai : la clé courante 0x88 par défaut, et une clé devinée par l'histogramme des octets pour les fichiers `.rd`.
- Résultat : avec le profil officiel BRM, LightBurn 2.2.01 commence en 0x88, puis envoie le paquet de reconnaissance embrouillé avec 0x13 et garde cette clé ; ses fichiers `.rd` sont aussi en 0x13. Sur un fichier réel, l'histogramme devinait 0x11 et toutes les commandes sortaient inconnues.
- Pourquoi : la clé dépend du profil d'appareil de LightBurn, pas seulement du contrôleur.
- À faire : reconnaître la clé sur le paquet `DA 00 05 7E` ; pour les fichiers, essayer aussi les clés connues, 0x13 comprise.
- Voir : `src/simbrm/protocols/ruida/parser.py` (`KNOWN_KEYS`), `tests/test_real_captures.py::test_lightburn_switches_to_key_0x13_with_the_probe` (demande les fichiers de capture facultatifs).

## 4. Pas de thread pour le serveur UDP

- Essai : faire tourner le contrôleur UDP à côté de la fenêtre Qt.
- Résultat : un thread de réception à sockets bloquantes livrerait les travaux hors du thread de la fenêtre, où les objets Qt ne doivent pas être utilisés.
- Pourquoi : les objets Qt appartiennent au thread qui les a créés.
- À faire : `QUdpSocket` servi par la boucle d'événements de Qt ; paquets lus par lots (`MAX_DATAGRAMS_PER_CALL`) pour que la fenêtre reste réactive ; travaux transmis par des signaux Qt.
- Voir : `src/simbrm/inputs/ruida_udp.py` (`RuidaUdpServer`).

## 5. Port 50200 déjà pris par un autre programme

- Essai : allumer la liaison LightBurn alors qu'un autre programme (souvent un second simulateur) écoute déjà sur le port 50200 ou 50207.
- Résultat : `bind` échoue.
- Pourquoi : le port est ouvert de façon exclusive (voir 6).
- À faire : tester `AddressInUseError`, lever le drapeau `port_in_use` et choisir le message d'après le drapeau, pas d'après le texte de l'erreur, qui dépend de la langue ; décocher le menu.
- Voir : `tests/test_ruida_udp.py::test_busy_port_gives_a_message`, `tests/test_ruida_udp.py::test_busy_port_unchecks_the_menu`, `tests/test_robustness.py::test_busy_port_message_is_clear`.

## 6. Port UDP partagé par défaut sous Windows

- Essai : `bind` sans drapeau.
- Résultat : deux simulateurs ouverts pouvaient prendre le même port et se voler les paquets sans rien dire.
- Pourquoi : sous Windows, Qt partage l'adresse par défaut.
- À faire : `bind` avec `QUdpSocket.BindFlag.DontShareAddress`.
- Voir : `src/simbrm/inputs/ruida_udp.py` (`RuidaUdpServer.start`), `tests/test_ruida_udp.py::test_busy_port_gives_a_message`.

## 7. Déplacements relatifs au-delà de +8191 µm

- Essai : la règle de MeerK40t, coordonnées absolues seulement si |d| > 8192.
- Résultat : un déplacement relatif de +8192 µm est relu −8192.
- Pourquoi : les valeurs relatives sont des entiers signés sur 14 bits, de −8192 à +8191.
- À faire : passer en absolu dès que d sort de −8192..+8191.
- Voir : `src/simbrm/protocols/ruida/encoder.py`, `tests/test_codec.py::test_s14_round_trip`.

## 8. Les fichiers `.rd` denses trompent la recherche de clé

- Essai : deviner la clé d'après l'octet le plus fréquent (`magic + 1`, parce que 0 domine d'habitude).
- Résultat : un fichier de 20 000 petits segments était mal lu (mauvaise clé).
- Pourquoi : avec beaucoup de petits déplacements relatifs, 0 ne domine plus.
- À faire : s'il reste des commandes inconnues, essayer aussi les clés connues et garder la lecture qui en laisse le moins.
- Voir : `src/simbrm/protocols/ruida/parser.py` (`parse_scrambled`), `tests/test_performance.py::test_dense_file_is_read_with_the_usual_key`.

## 9. Repère du lanceur comparé par la date

- Essai : « prêt » quand le repère `.venv\simbrm_ready.txt` est plus récent que `requirements.txt`.
- Résultat : après un `git checkout`, `requirements.txt` est plus récent sans avoir changé ; le lanceur se disait « pas prêt » et réinstallait les paquets, et le test de l'environnement réel échouait sur un poste de développement.
- Pourquoi : git réécrit le fichier, et donc sa date, au checkout.
- À faire : écrire le SHA-256 de `requirements.txt` dans le repère et le comparer ; sauter le test de l'environnement réel quand `.venv` n'a pas été préparé par le lanceur (clone neuf, intégration continue).
- Voir : `tools/run_simulator.ps1` (`Test-Ready`), `tests/test_launcher.py::test_new_file_date_with_the_same_content_stays_ready`.

## 10. `Get-FileHash` introuvable dans Windows PowerShell 5.1

- Essai : `Get-FileHash` dans le lanceur.
- Résultat : « terme non reconnu comme nom d'applet de commande » quand `powershell` est lancé depuis PowerShell 7 (par exemple par les tests lancés depuis une console PowerShell 7).
- Pourquoi : Windows PowerShell 5.1 hérite de `PSModulePath`, qui donne alors d'abord les modules de PowerShell 7.
- À faire : calculer le SHA-256 avec .NET (`System.Security.Cryptography.SHA256`).
- Voir : `tools/run_simulator.ps1` (`Get-RequirementsHash`), `tests/test_launcher.py`.

## 11. Accents dans les scripts PowerShell

- Essai : des scripts PowerShell avec des messages accentués.
- Résultat : les accents sortaient abîmés.
- Pourquoi : Windows PowerShell 5.1 lit un script sans BOM comme de l'ANSI.
- À faire : des messages en ASCII seulement dans les scripts.
- Voir : `tools/run_simulator.ps1` (commentaire de tête), `tests/test_launcher.py::test_launcher_messages_are_plain_ascii`.

## 12. Virgule décimale dans l'interface anglaise

- Essai : des champs `QDoubleSpinBox` avec la langue anglaise choisie.
- Résultat : « 600,0 mm » affiché en anglais.
- Pourquoi : les champs suivent les paramètres régionaux de Windows, pas la langue du simulateur.
- À faire : `QLocale.setDefault` d'après la langue choisie, au démarrage.
- Voir : `src/simbrm/__main__.py` (`apply_number_locale`), `tests/test_english_window.py::test_number_fields_use_a_decimal_point_in_english`.

## 13. Tests qui écrivent dans le vrai `%LOCALAPPDATA%`

- Essai : lancer les tests et les outils hors écran tels quels.
- Résultat : des lignes écrites dans le vrai journal SQLite, et la fermeture d'une fenêtre hors écran aurait écrasé les réglages de l'utilisateur.
- Pourquoi : les chemins des données viennent de `LOCALAPPDATA`.
- À faire : une fixture autouse qui envoie `LOCALAPPDATA` vers un dossier temporaire ; des outils qui travaillent dans un dossier temporaire.
- Voir : `tests/conftest.py`, `tests/test_settings.py::test_tools_never_write_the_real_settings`.

## 14. Qt hors écran sans polices

- Essai : `QT_QPA_PLATFORM=offscreen` pour les tests et les captures d'écran.
- Résultat : les textes étaient dessinés en petits carrés.
- Pourquoi : la plateforme offscreen ne trouve pas de police seule.
- À faire : donner `QT_QPA_FONTDIR` = `%WINDIR%\Fonts`.
- Voir : `tests/conftest.py`.
