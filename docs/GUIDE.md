# Guide d'utilisation du simulateur BRM

Ce guide suit la procédure du Fab Lab ULB pour la découpeuse **BRM Pro 1300**
(`docs/SOURCES_FABLAB.md` §4), geste par geste, dans le simulateur. Pour l'installer et le
lancer : `README.md`, « Pour les utilisateurs ».

Sources : **[M p.N]** = manuel BRM, page N ; **[FL]** = guide du Fab Lab ULB (détails dans
`docs/SOURCES_FABLAB.md`). Ce qui est marqué **supposé** n'a pas encore été vérifié sur la
vraie machine.

English version: [`docs/en/GUIDE.md`](en/GUIDE.md). Menu **Langue / Language** : Français ou
English, appliqué au prochain démarrage ; le panneau et l'écran de la machine restent en
anglais.

Les captures sont refaites, depuis la racine du dépôt, par
`$env:PYTHONPATH="src"; .\.venv\Scripts\python.exe tools/screenshots.py --guide`
(dossier `docs/guide/`).

## 1. La fenêtre

![Fenêtre à l'ouverture](guide/guide-1.png)

- **À gauche, trois onglets** : « Missions » (exercices guidés, avec une consigne et un
  score, § 5), « Formation » (formation guidée) et « Avant envoi » (liste avant
  d'envoyer). Les colonnes se règlent en glissant leurs séparations ; ce qui ne tient pas
  dans la fenêtre défile (rien n'est coupé). Menu **Aide** : fiches des paramètres,
  raccourcis clavier, à propos (version, sources, licences).
- **Au centre, le plateau** de 1300 × 900 mm [FL], vu de dessus, l'arrière en haut. Le
  zéro de la machine est **en haut à droite** (profil BRM de LightBurn) : X grandit vers la
  gauche, Y vers le bas. Molette : zoom ; glisser : déplacer la vue ; double-clic : tout voir.
- **À droite, « Panneau de la machine »** : l'écran et les touches du contrôleur Ruida
  RD320-N d'après le manuel [M p.32], en grille simplifiée (**supposé**). Ce panneau reste à
  confirmer sur la Pro 1300 ; la touche **Focus** vient du guide du Fab Lab [FL] et manque
  au manuel (à confirmer). Dessous, le **panneau d'allumage** du côté droit de la machine
  (arrêt d'urgence, clés, bouton reset n° 2).
- **En bas à droite, « Contrôle et matériau »** : le matériau posé sur le plateau, le
  résultat de la découpe et les alertes du **contrôleur d'erreurs**.
- **Barre d'outils** (Frame, Start/Pause, Stop, Pas à pas, ×10) : les commandes que l'on
  lance depuis le PC. Le bouton ×10 accélère l'horloge du simulateur.
- **Barre d'état**, tout en bas : messages, avancement, état de la machine.

Une infobulle explique chaque touche quand on la survole.

## 2. Allumer et faire la prise de référence

Sur la vraie machine, d'après le guide du Fab Lab [FL] :

1. scanner le boîtier (pas simulé) ;
2. vérifier que l'arrêt d'urgence n'est pas enclenché ;
3. tourner la clé n° 1 ;
4. mettre la clé n° 3 et l'interrupteur n° 4 sur « on » s'ils sont sur « off » ;
5. appuyer sur le bouton reset n° 2.

Dans le simulateur, la machine est déjà sous tension à l'ouverture (**supposé**). La
mission 1 fait faire tout l'allumage, sur le panneau d'allumage.

La **prise de référence** (homing) est obligatoire avant de bouger les axes [FL] : touche
**Reset**, puis **Enter**. Tant qu'elle n'est pas faite, le contrôleur d'erreurs affiche
« [bloquante] la prise de référence n'est pas faite ».

![Panneau après la prise de référence](guide/guide-2.png)

## 3. Préparer le travail

### Dans LightBurn

D'après le guide du Fab Lab [FL] :

- **Line** = découpe ou gravure vectorielle ; **Fill** = gravure matricielle ;
- régler **Speed**, **Power Max** et **Pass Count** ; **ne pas changer Power Min** ;
- **Output** sur off = cette couleur n'est pas découpée ;
- **Start From = Absolute Coords** ;
- **Preview** pour connaître le temps.

Puis envoyer le travail au simulateur, de deux façons :

- par la liaison : dans LightBurn, créer un appareil Ruida relié en Ethernet/UDP à l'adresse
  `127.0.0.1` ; dans le simulateur, cocher « Liaison › Recevoir de LightBurn (127.0.0.1) »
  (le choix est retenu pour la prochaine ouverture) ; puis cliquer sur Envoyer dans LightBurn.
  Essayé avec LightBurn 2.2.01 (captures du 11/11/2026) : Envoyer, Démarrer et Cadrer
  marchent ; Suspendre et Arrêter sont traités, mais pas encore vus sur une capture ;
- ou enregistrer un fichier `.rd` dans LightBurn, puis l'ouvrir dans le simulateur : menu
  « Fichier › Ouvrir un fichier .rd… » (Ctrl+O), ou glisser le fichier sur le plateau.

Pour refaire l'exemple de ce guide sans LightBurn : ouvrir
`tests/fixtures/synthetic/square_50mm.rd` (un carré de 50 mm).

### Poser la plaque

Choisir le matériau dans « Contrôle et matériau » : une plaque de 600 × 400 mm est posée
dans le coin du plateau. Le menu « Plaque › Dimensions et position… » change sa taille et sa
place ; on peut aussi la glisser avec **Ctrl + glisser**. Un travail qui déborde de la plaque
est signalé par le contrôleur d'erreurs.

### Régler un calque au panneau (facultatif)

Au Fab Lab, les réglages se font dans LightBurn. On peut aussi les changer au panneau
[M p.36] : **Enter** choisit le premier calque, **Z±** change de calque, **Enter** ouvre
la fenêtre « Layer set » ; **Z±** passe d'un réglage à l'autre, **CL** puis les chiffres
changent la valeur, **Enter** valide. **Esc** quitte ensuite le choix du calque (**supposé** :
le manuel ne parle que de CL).

Dans la capture, la fenêtre « Layer set » règle le carré à 40 mm/s et 95 %, sur du
contreplaqué 3,5 mm. Hors de cette fenêtre, au repos, les champs `Spd:` et `Pow:` de l'écran
montrent les réglages des touches manuelles, pas ceux du calque [M p.34].

![Travail chargé, plaque posée, calque réglé dans « Layer set »](guide/guide-3.png)

## 4. Découper

### Autofocus

Dans l'ordre du guide du Fab Lab [FL] :

1. Descendre un peu le lit : **Z−** (Z+ et Z− montent et descendent le lit).
2. Amener la tête **au-dessus du matériau** avec les flèches X± et Y± (flèche gauche = X+,
   la tête s'éloigne du zéro vers la gauche).
3. **Focus**, puis **Enter**.

L'autofocus est obligatoire avant la découpe [FL]. Dans le simulateur :

- au-dessus du vide, il est refusé (**supposé**) ;
- le lit amène la surface de la plaque au point de focale (**supposé** : 195 mm au-dessus du
  bas de la course du lit) ;
- sans autofocus, Start n'est pas refusé, mais rien ne traverse : le faisceau est flou
  (**supposé**).

### Frame

Touche **Frame** : la tête parcourt le cadre du travail [M p.32-33] (laser éteint dans le
simulateur). On vérifie que le cadre tient sur la plaque, et on laisse le Frame aller
jusqu'au bout (les missions ne comptent qu'un Frame complet). Dans la capture, le cadrage est en cours : la tête suit le
contour du carré, la barre d'état montre « Cadrage » et « Machine : cadrage ».

![Frame en cours, après l'autofocus](guide/guide-4.png)

### Start et résultat

Touche **Start/Pause**. La tête suit le travail ; le trait apparaît sur la plaque. À la fin,
l'écran affiche « Finish » (intitulé **supposé**) et « Contrôle et matériau » donne le
résultat de chaque calque :

- vert, **traversé** ;
- orange, **pas traversé** ;
- brun, **traversé, bords brûlés**.

Après la découpe, l'extracteur aspire encore 20 s (**supposé**) : ne pas ouvrir le capot
avant la fin (la barre d'état compte les secondes).

![Découpe finie : le carré traverse](guide/guide-5.png)

Relancer Start **sans changer les réglages** recoupe sur la même plaque : l'énergie des
découpes successives au même endroit s'additionne (**supposé**), et le résultat l'indique
(« après 2 découpes sur la plaque »). Changer un réglage du calque, déplacer la plaque ou
changer de matériau compte comme une plaque neuve : pas de cumul.

Les résultats viennent d'un modèle simple du matériau : seuils **supposés**, recalés sur les
essais d'Ion et sur les réglages des projets de BRM quand il y en a
(`src/simbrm/materials/materials.yaml`).

Dans « Périphériques », la case **aspiration haute (gravure)** choisit la sortie de
l'aspiration : basse pour une découpe (case décochée, au départ), haute pour une gravure
(manuel d'installation BRM). Le contrôleur d'erreurs signale une sortie qui ne va pas.

### Arrêter

- **Stop** arrête le travail.
- **Arrêt d'urgence** (gros bouton rouge) : tout s'arrête, une alarme s'affiche [M p.43].
  Pour repartir :
  1. cliquer de nouveau sur le bouton (on le déverrouille d'un quart de tour) [M p.43] ;
  2. bouton **reset n° 2** (le manuel dit « reset button on the right side » : ce bouton est
     un choix provisoire, à confirmer) ;
  3. **Enter** efface le message ;
  4. **HOME**, puis **Enter** : « XY Axis Reset » refait la référence de X et Y ;
  5. la hauteur du lit est alors inconnue (Z− refusé) : **HOME**, choisir « Z Axis Reset »,
     **Enter** ; ou bien **Reset** puis **Enter**.

### Remettre à propre

- **Plaque › Nouvelle plaque** (Ctrl+Maj+N) : même matériau, même taille et même place,
  mais plaque neuve : le trait coupé, les marques, les résultats et l'énergie cumulée sont
  effacés.
- **Fichier › Effacer le travail du plateau** (Ctrl+Maj+Suppr) : plus aucun travail chargé ;
  la machine reste allumée et garde sa référence.
- Au panneau : **File**, choisir le fichier (Y±), **CL** (« Delete »), puis **Enter** (Ok) ou
  **Esc** (Exit). La touche CL pour « Delete » est **supposée** ; un fichier en cours
  d'exécution ne se supprime pas.
- Un nouveau travail (ouvert ou envoyé par LightBurn) remplace toujours l'affichage du
  précédent.

## 5. Missions

![Mission 3 commencée](guide/guide-6.png)

1. Choisir une mission dans la liste, puis **Commencer** : la machine et la plaque sont
   préparées, la consigne s'affiche.
2. Faire les gestes demandés, au panneau ou à la souris.
3. **Terminer et corriger** : le score s'affiche, avec ce qui était juste ou faux.

Les missions actuelles :

1. allumer la machine et faire la prise de référence ;
2. autofocus et Frame avant la découpe ;
3. découper un carré dans du contreplaqué 3,5 mm (trouver la vitesse et la puissance). Seule
   la dernière découpe allée jusqu'au bout est notée, seule : le cumul sur la plaque est
   donné pour information (provisoire) ;
4. graver un carré en Fill sans brûler ;
5. réagir à une Water Error, puis à un arrêt d'urgence (gestes en partie **supposés**, dits
   dans la consigne) ;
6. User Origin : découper au bon endroit ;
7. découper le **Tower Bridge** de BRM dans du MDF 3 mm (projet réel, réglages de la fiche de
   BRM) ;
8. graver et découper **« BRM 15 ans »** sur une plaque ABS (projet réel ; le contour est à
   régler comme sur la fiche).

Les missions 7 et 8 durent longtemps (43 et 71 minutes de machine) : prendre l'horloge ×10.
En **examen** (missions 1 à 6, provisoire), les titres sont neutres : ils ne donnent pas la
marche à suivre.

Le menu « Journal › Scores et essais… » garde les scores et chaque essai de découpe, sur ce
PC (`%LOCALAPPDATA%\simbrm\journal.sqlite`). Un score ou un message est gardé dans la
langue de la séance où il a été noté.

## 6. Calibration

Le menu « Calibration » charge des pièces d'essai :

- **grille de test matériau** : des carrés, vitesse en colonnes, puissance en lignes, comme
  le test de matériau de LightBurn ;
- **peigne de kerf**, puis « Mesurer le peigne » (pied à coulisse virtuel) : la largeur du
  trait ;
- **rampe de focale**, puis « Lire la rampe » (loupe) : où le trait est le plus fin.

Pour mesurer une pièce, choisir le matériau **avant** de la découper, et ne la découper
qu'une fois sur la plaque. Après deux découpes, la mesure est refusée : « Une seule découpe
par plaque : poser une plaque neuve (autre matériau, ou plaque déplacée), puis redécouper… ».
