"""Searchable worldwide country / city data (offline), extendable with GeoNames files or your own cities.

The built-in table holds the capital and the main cities of every country. For a bigger list, import a
GeoNames "cities" file (see CountryCityDatabase.load_geonames) or add single cities with add_city.
"""
import unicodedata

from .jsonstore import load_json, save_json
from .validator import CoordinateValidator, ValidationError


def flag(code):
    """Flag emoji for a two-letter country code (a globe when there is none)."""
    code = (code or "").strip().upper()
    if len(code) == 2 and code.isalpha() and code.isascii():
        return "".join(chr(0x1F1E6 + ord(c) - 65) for c in code)
    return "\U0001F310"


def _norm(text):
    """Lower-case and accent-free, so 'Sao' finds 'Sao Paulo' and 'sao paulo' too."""
    t = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in t if not unicodedata.combining(c)).lower().strip()


class City:
    def __init__(self, name, lat, lon, region="", population=0, country=""):
        self.name, self.lat, self.lon = name, float(lat), float(lon)
        self.region, self.population, self.country = region or "", int(population or 0), country

    def label(self):
        return f"{self.name}, {self.region}" if self.region and self.region != self.name else self.name

    def __repr__(self):
        return f"City({self.name!r}, {self.lat}, {self.lon})"


class Country:
    def __init__(self, code, name):
        self.code, self.name, self.cities = code, name, []

    @property
    def flag(self):
        return flag(self.code)

    def label(self):
        return f"{self.flag} {self.name}"

    def __repr__(self):
        return f"Country({self.code!r}, {self.name!r})"


# CC|Country|City:lat:lon[:region[:population in thousands]];...   (capital first)
_DATA = """
AF|Afghanistan|Kabul:34.5553:69.2075:Kabul:4600;Kandahar:31.6289:65.7372;Herat:34.3529:62.2040
AL|Albania|Tirana:41.3275:19.8187:Tirana:420;Durres:41.3246:19.4565
DZ|Algeria|Algiers:36.7538:3.0588:Algiers:2800;Oran:35.6969:-0.6331;Constantine:36.3650:6.6147
AD|Andorra|Andorra la Vella:42.5063:1.5218
AO|Angola|Luanda:-8.8390:13.2894:Luanda:2800;Huambo:-12.7761:15.7392
AG|Antigua and Barbuda|Saint John's:17.1274:-61.8468
AR|Argentina|Buenos Aires:-34.6037:-58.3816:Buenos Aires:2900;Cordoba:-31.4201:-64.1888;Rosario:-32.9442:-60.6505;Mendoza:-32.8895:-68.8458
AM|Armenia|Yerevan:40.1792:44.4991:Yerevan:1090
AU|Australia|Canberra:-35.2809:149.1300;Sydney:-33.8688:151.2093:New South Wales:5300;Melbourne:-37.8136:144.9631:Victoria:5000;Brisbane:-27.4698:153.0251:Queensland:2500;Perth:-31.9505:115.8605:Western Australia:2100;Adelaide:-34.9285:138.6007;Hobart:-42.8821:147.3272;Darwin:-12.4634:130.8456
AT|Austria|Vienna:48.2082:16.3738:Vienna:1900;Graz:47.0707:15.4395;Salzburg:47.8095:13.0550
AZ|Azerbaijan|Baku:40.4093:49.8671:Baku:2300
BS|Bahamas|Nassau:25.0343:-77.3963
BH|Bahrain|Manama:26.2285:50.5860
BD|Bangladesh|Dhaka:23.8103:90.4125:Dhaka:10300;Chittagong:22.3569:91.7832
BB|Barbados|Bridgetown:13.1132:-59.5988
BY|Belarus|Minsk:53.9006:27.5590:Minsk:2000
BE|Belgium|Brussels:50.8503:4.3517;Antwerp:51.2194:4.4025;Ghent:51.0543:3.7174
BZ|Belize|Belmopan:17.2510:-88.7590;Belize City:17.4995:-88.1976
BJ|Benin|Porto-Novo:6.4969:2.6289;Cotonou:6.3703:2.3912
BT|Bhutan|Thimphu:27.4728:89.6390
BO|Bolivia|Sucre:-19.0196:-65.2619;La Paz:-16.4897:-68.1193;Santa Cruz:-17.7833:-63.1821
BA|Bosnia and Herzegovina|Sarajevo:43.8563:18.4131
BW|Botswana|Gaborone:-24.6282:25.9231
BR|Brazil|Brasilia:-15.7939:-47.8828:Federal District:3000;Sao Paulo:-23.5505:-46.6333:Sao Paulo:12300;Rio de Janeiro:-22.9068:-43.1729:Rio de Janeiro:6700;Salvador:-12.9777:-38.5016;Fortaleza:-3.7319:-38.5267;Belo Horizonte:-19.9167:-43.9345;Manaus:-3.1190:-60.0217;Curitiba:-25.4284:-49.2733;Recife:-8.0476:-34.8770;Porto Alegre:-30.0346:-51.2177
BN|Brunei|Bandar Seri Begawan:4.9031:114.9398
BG|Bulgaria|Sofia:42.6977:23.3219;Plovdiv:42.1354:24.7453;Varna:43.2141:27.9147
BF|Burkina Faso|Ouagadougou:12.3714:-1.5197
BI|Burundi|Gitega:-3.4271:29.9246;Bujumbura:-3.3614:29.3599
CV|Cabo Verde|Praia:14.9331:-23.5133
KH|Cambodia|Phnom Penh:11.5564:104.9282;Siem Reap:13.3671:103.8448
CM|Cameroon|Yaounde:3.8480:11.5021;Douala:4.0511:9.7679
CA|Canada|Ottawa:45.4215:-75.6972:Ontario:1000;Toronto:43.6532:-79.3832:Ontario:2800;Montreal:45.5017:-73.5673:Quebec:1800;Vancouver:49.2827:-123.1207:British Columbia:660;Calgary:51.0447:-114.0719:Alberta:1300;Edmonton:53.5461:-113.4938:Alberta:1000;Winnipeg:49.8951:-97.1384:Manitoba:750;Quebec City:46.8139:-71.2080:Quebec:540;Halifax:44.6488:-63.5752:Nova Scotia:440
CF|Central African Republic|Bangui:4.3947:18.5582
TD|Chad|N'Djamena:12.1348:15.0557
CL|Chile|Santiago:-33.4489:-70.6693:Santiago:6200;Valparaiso:-33.0472:-71.6127;Concepcion:-36.8201:-73.0444
CN|China|Beijing:39.9042:116.4074:Beijing:21500;Shanghai:31.2304:121.4737:Shanghai:24900;Guangzhou:23.1291:113.2644:Guangdong:15000;Shenzhen:22.5431:114.0579:Guangdong:13000;Chengdu:30.5728:104.0668:Sichuan:16000;Chongqing:29.4316:106.9123:Chongqing:15000;Wuhan:30.5928:114.3055:Hubei:11000;Xi'an:34.3416:108.9398:Shaanxi:9000;Hangzhou:30.2741:120.1551:Zhejiang:10000;Nanjing:32.0603:118.7969:Jiangsu:9000;Tianjin:39.3434:117.3616:Tianjin:13000;Harbin:45.8038:126.5350:Heilongjiang:5000
CO|Colombia|Bogota:4.7110:-74.0721:Bogota:7400;Medellin:6.2476:-75.5658:Antioquia:2500;Cali:3.4516:-76.5320:Valle del Cauca:2200;Cartagena:10.3910:-75.4794:Bolivar:1000;Barranquilla:10.9685:-74.7813:Atlantico:1200
KM|Comoros|Moroni:-11.7172:43.2473
CG|Congo (Republic of the)|Brazzaville:-4.2634:15.2429;Pointe-Noire:-4.7761:11.8635
CD|Congo (Democratic Republic of the)|Kinshasa:-4.4419:15.2663:Kinshasa:14300;Lubumbashi:-11.6609:27.4794;Goma:-1.6585:29.2205
CR|Costa Rica|San Jose:9.9281:-84.0907
HR|Croatia|Zagreb:45.8150:15.9819;Split:43.5081:16.4402;Dubrovnik:42.6507:18.0944
CU|Cuba|Havana:23.1136:-82.3666;Santiago de Cuba:20.0247:-75.8219
CY|Cyprus|Nicosia:35.1856:33.3823;Limassol:34.7071:33.0226
CZ|Czechia|Prague:50.0755:14.4378;Brno:49.1951:16.6068;Ostrava:49.8209:18.2625
DK|Denmark|Copenhagen:55.6761:12.5683;Aarhus:56.1629:10.2039;Odense:55.4038:10.4024
DJ|Djibouti|Djibouti:11.8251:42.5903
DM|Dominica|Roseau:15.3092:-61.3794
DO|Dominican Republic|Santo Domingo:18.4861:-69.9312;Santiago de los Caballeros:19.4517:-70.6970
EC|Ecuador|Quito:-0.1807:-78.4678;Guayaquil:-2.1710:-79.9224
EG|Egypt|Cairo:30.0444:31.2357:Cairo:9500;Alexandria:31.2001:29.9187;Giza:30.0131:31.2089;Luxor:25.6872:32.6396;Aswan:24.0889:32.8998
SV|El Salvador|San Salvador:13.6929:-89.2182
GQ|Equatorial Guinea|Malabo:3.7500:8.7833
ER|Eritrea|Asmara:15.3229:38.9251
EE|Estonia|Tallinn:59.4370:24.7536;Tartu:58.3780:26.7290
SZ|Eswatini|Mbabane:-26.3054:31.1367
ET|Ethiopia|Addis Ababa:8.9806:38.7578:Addis Ababa:3400;Dire Dawa:9.6009:41.8501
FJ|Fiji|Suva:-18.1416:178.4419
FI|Finland|Helsinki:60.1699:24.9384;Espoo:60.2055:24.6559;Tampere:61.4978:23.7610;Turku:60.4518:22.2666
FR|France|Paris:48.8566:2.3522:Ile-de-France:2100;Marseille:43.2965:5.3698;Lyon:45.7640:4.8357;Toulouse:43.6047:1.4442;Nice:43.7102:7.2620;Nantes:47.2184:-1.5536;Bordeaux:44.8378:-0.5792;Strasbourg:48.5734:7.7521;Lille:50.6292:3.0573
GA|Gabon|Libreville:0.4162:9.4673
GM|Gambia|Banjul:13.4549:-16.5790
GE|Georgia|Tbilisi:41.7151:44.8271;Batumi:41.6168:41.6367
DE|Germany|Berlin:52.5200:13.4050:Berlin:3700;Munich:48.1351:11.5820:Bavaria:1500;Hamburg:53.5511:9.9937;Frankfurt:50.1109:8.6821;Cologne:50.9375:6.9603;Stuttgart:48.7758:9.1829;Dusseldorf:51.2277:6.7735;Leipzig:51.3397:12.3731;Dresden:51.0504:13.7373
GH|Ghana|Accra:5.6037:-0.1870;Kumasi:6.6885:-1.6244
GR|Greece|Athens:37.9838:23.7275:Attica:660;Thessaloniki:40.6401:22.9444;Heraklion:35.3387:25.1442
GD|Grenada|Saint George's:12.0561:-61.7488
GT|Guatemala|Guatemala City:14.6349:-90.5069
GN|Guinea|Conakry:9.6412:-13.5784
GW|Guinea-Bissau|Bissau:11.8636:-15.5977
GY|Guyana|Georgetown:6.8013:-58.1551
HT|Haiti|Port-au-Prince:18.5944:-72.3074
HN|Honduras|Tegucigalpa:14.0723:-87.1921;San Pedro Sula:15.5000:-88.0333
HU|Hungary|Budapest:47.4979:19.0402;Debrecen:47.5316:21.6273
IS|Iceland|Reykjavik:64.1466:-21.9426
IN|India|New Delhi:28.6139:77.2090;Mumbai:19.0760:72.8777:Maharashtra:12400;Delhi:28.7041:77.1025:Delhi:16700;Bengaluru:12.9716:77.5946:Karnataka:8400;Hyderabad:17.3850:78.4867:Telangana:6800;Chennai:13.0827:80.2707:Tamil Nadu:7100;Kolkata:22.5726:88.3639:West Bengal:4500;Ahmedabad:23.0225:72.5714;Pune:18.5204:73.8567;Jaipur:26.9124:75.7873;Lucknow:26.8467:80.9462
ID|Indonesia|Jakarta:-6.2088:106.8456:Jakarta:10500;Surabaya:-7.2575:112.7521;Bandung:-6.9175:107.6191;Medan:3.5952:98.6722;Denpasar:-8.6705:115.2126;Makassar:-5.1477:119.4327
IR|Iran|Tehran:35.6892:51.3890:Tehran:8700;Mashhad:36.2605:59.6168;Isfahan:32.6546:51.6680;Shiraz:29.5918:52.5837;Tabriz:38.0962:46.2738
IQ|Iraq|Baghdad:33.3152:44.3661:Baghdad:7200;Basra:30.5085:47.7804;Mosul:36.3350:43.1189;Erbil:36.1901:44.0091
IE|Ireland|Dublin:53.3498:-6.2603;Cork:51.8985:-8.4756;Galway:53.2707:-9.0568
IL|Israel|Jerusalem:31.7683:35.2137;Tel Aviv:32.0853:34.7818;Haifa:32.7940:34.9896
IT|Italy|Rome:41.9028:12.4964:Lazio:2800;Milan:45.4642:9.1900:Lombardy:1400;Naples:40.8518:14.2681;Turin:45.0703:7.6869;Florence:43.7696:11.2558;Venice:45.4408:12.3155;Bologna:44.4949:11.3426;Palermo:38.1157:13.3615;Genoa:44.4056:8.9463
JM|Jamaica|Kingston:17.9712:-76.7936
JP|Japan|Tokyo:35.6762:139.6503:Tokyo:13900;Yokohama:35.4437:139.6380:Kanagawa:3700;Osaka:34.6937:135.5023:Osaka:2700;Nagoya:35.1815:136.9066:Aichi:2300;Sapporo:43.0618:141.3545:Hokkaido:1900;Fukuoka:33.5904:130.4017:Fukuoka:1600;Kobe:34.6901:135.1956:Hyogo:1500;Kyoto:35.0116:135.7681:Kyoto:1500;Kawasaki:35.5309:139.7030:Kanagawa:1500;Hiroshima:34.3853:132.4553:Hiroshima:1200;Sendai:38.2682:140.8694:Miyagi:1100;Naha:26.2124:127.6809:Okinawa:320
JO|Jordan|Amman:31.9454:35.9284;Aqaba:29.5321:35.0063
KZ|Kazakhstan|Astana:51.1694:71.4491;Almaty:43.2220:76.8512;Shymkent:42.3417:69.5901
KE|Kenya|Nairobi:-1.2921:36.8219:Nairobi:4400;Mombasa:-4.0435:39.6682;Kisumu:-0.0917:34.7680
KI|Kiribati|Tarawa:1.4518:173.0000
KP|North Korea|Pyongyang:39.0392:125.7625
KR|South Korea|Seoul:37.5665:126.9780:Seoul:9700;Busan:35.1796:129.0756;Incheon:37.4563:126.7052;Daegu:35.8714:128.6014;Jeju:33.4996:126.5312
KW|Kuwait|Kuwait City:29.3759:47.9774
KG|Kyrgyzstan|Bishkek:42.8746:74.5698
LA|Laos|Vientiane:17.9757:102.6331;Luang Prabang:19.8845:102.1348
LV|Latvia|Riga:56.9496:24.1052
LB|Lebanon|Beirut:33.8938:35.5018
LS|Lesotho|Maseru:-29.3167:27.4833
LR|Liberia|Monrovia:6.3005:-10.7969
LY|Libya|Tripoli:32.8872:13.1913;Benghazi:32.1194:20.0868
LI|Liechtenstein|Vaduz:47.1410:9.5209
LT|Lithuania|Vilnius:54.6872:25.2797;Kaunas:54.8985:23.9036
LU|Luxembourg|Luxembourg:49.6116:6.1319
MG|Madagascar|Antananarivo:-18.8792:47.5079
MW|Malawi|Lilongwe:-13.9626:33.7741;Blantyre:-15.7861:35.0058
MY|Malaysia|Kuala Lumpur:3.1390:101.6869:Kuala Lumpur:1800;George Town:5.4141:100.3288;Johor Bahru:1.4927:103.7414;Kota Kinabalu:5.9804:116.0735
MV|Maldives|Male:4.1755:73.5093
ML|Mali|Bamako:12.6392:-8.0029
MT|Malta|Valletta:35.8989:14.5146
MH|Marshall Islands|Majuro:7.0897:171.3803
MR|Mauritania|Nouakchott:18.0735:-15.9582
MU|Mauritius|Port Louis:-20.1609:57.5012
MX|Mexico|Mexico City:19.4326:-99.1332:Mexico City:9200;Guadalajara:20.6597:-103.3496;Monterrey:25.6866:-100.3161;Puebla:19.0414:-98.2063;Tijuana:32.5149:-117.0382;Cancun:21.1619:-86.8515;Merida:20.9674:-89.5926
FM|Micronesia|Palikir:6.9248:158.1610
MD|Moldova|Chisinau:47.0105:28.8638
MC|Monaco|Monaco:43.7384:7.4246
MN|Mongolia|Ulaanbaatar:47.8864:106.9057
ME|Montenegro|Podgorica:42.4304:19.2594
MA|Morocco|Rabat:34.0209:-6.8416;Casablanca:33.5731:-7.5898;Marrakesh:31.6295:-7.9811;Fes:34.0181:-5.0078
MZ|Mozambique|Maputo:-25.9692:32.5732
MM|Myanmar|Naypyidaw:19.7633:96.0785;Yangon:16.8409:96.1735;Mandalay:21.9588:96.0891
NA|Namibia|Windhoek:-22.5609:17.0658
NR|Nauru|Yaren:-0.5477:166.9209
NP|Nepal|Kathmandu:27.7172:85.3240;Pokhara:28.2096:83.9856
NL|Netherlands|Amsterdam:52.3676:4.9041;Rotterdam:51.9244:4.4777;The Hague:52.0705:4.3007;Utrecht:52.0907:5.1214
NZ|New Zealand|Wellington:-41.2866:174.7756;Auckland:-36.8509:174.7645;Christchurch:-43.5321:172.6362;Queenstown:-45.0312:168.6626
NI|Nicaragua|Managua:12.1364:-86.2514
NE|Niger|Niamey:13.5116:2.1254
NG|Nigeria|Abuja:9.0765:7.3986;Lagos:6.5244:3.3792:Lagos:14800;Kano:12.0022:8.5920;Ibadan:7.3775:3.9470;Port Harcourt:4.8156:7.0498
MK|North Macedonia|Skopje:41.9973:21.4280
NO|Norway|Oslo:59.9139:10.7522;Bergen:60.3913:5.3221;Trondheim:63.4305:10.3951;Tromso:69.6492:18.9553
OM|Oman|Muscat:23.5880:58.3829
PK|Pakistan|Islamabad:33.6844:73.0479;Karachi:24.8607:67.0011:Sindh:14900;Lahore:31.5204:74.3587;Faisalabad:31.4504:73.1350;Peshawar:34.0151:71.5249
PW|Palau|Ngerulmud:7.5004:134.6243
PS|Palestine|Ramallah:31.9038:35.2034;Gaza:31.5017:34.4668
PA|Panama|Panama City:8.9824:-79.5199
PG|Papua New Guinea|Port Moresby:-9.4438:147.1803
PY|Paraguay|Asuncion:-25.2637:-57.5759
PE|Peru|Lima:-12.0464:-77.0428:Lima:9700;Cusco:-13.5319:-71.9675;Arequipa:-16.4090:-71.5375
PH|Philippines|Manila:14.5995:120.9842:Metro Manila:1800;Quezon City:14.6760:121.0437;Cebu City:10.3157:123.8854;Davao:7.1907:125.4553
PL|Poland|Warsaw:52.2297:21.0122;Krakow:50.0647:19.9450;Gdansk:54.3520:18.6466;Wroclaw:51.1079:17.0385;Poznan:52.4064:16.9252
PT|Portugal|Lisbon:38.7223:-9.1393;Porto:41.1579:-8.6291;Faro:37.0194:-7.9304
QA|Qatar|Doha:25.2854:51.5310
RO|Romania|Bucharest:44.4268:26.1025;Cluj-Napoca:46.7712:23.6236;Timisoara:45.7489:21.2087
RU|Russia|Moscow:55.7558:37.6173:Moscow:12600;Saint Petersburg:59.9311:30.3609:Saint Petersburg:5400;Novosibirsk:55.0084:82.9357;Yekaterinburg:56.8389:60.6057;Kazan:55.8304:49.0661;Vladivostok:43.1155:131.8855;Sochi:43.5855:39.7231
RW|Rwanda|Kigali:-1.9441:30.0619
KN|Saint Kitts and Nevis|Basseterre:17.3026:-62.7177
LC|Saint Lucia|Castries:14.0101:-60.9875
VC|Saint Vincent and the Grenadines|Kingstown:13.1600:-61.2248
WS|Samoa|Apia:-13.8333:-171.7667
SM|San Marino|San Marino:43.9424:12.4578
ST|Sao Tome and Principe|Sao Tome:0.3365:6.7273
SA|Saudi Arabia|Riyadh:24.7136:46.6753:Riyadh:7500;Jeddah:21.4858:39.1925;Mecca:21.3891:39.8579;Medina:24.5247:39.5692;Dammam:26.4207:50.0888
SN|Senegal|Dakar:14.7167:-17.4677
RS|Serbia|Belgrade:44.7866:20.4489;Novi Sad:45.2671:19.8335
SC|Seychelles|Victoria:-4.6191:55.4513
SL|Sierra Leone|Freetown:8.4657:-13.2317
SG|Singapore|Singapore:1.3521:103.8198:Singapore:5600
SK|Slovakia|Bratislava:48.1486:17.1077;Kosice:48.7164:21.2611
SI|Slovenia|Ljubljana:46.0569:14.5058
SB|Solomon Islands|Honiara:-9.4456:159.9729
SO|Somalia|Mogadishu:2.0469:45.3182
ZA|South Africa|Pretoria:-25.7479:28.2293;Johannesburg:-26.2041:28.0473;Cape Town:-33.9249:18.4241:Western Cape:4600;Durban:-29.8587:31.0218;Port Elizabeth:-33.9608:25.6022
SS|South Sudan|Juba:4.8594:31.5713
ES|Spain|Madrid:40.4168:-3.7038:Madrid:3300;Barcelona:41.3874:2.1686:Catalonia:1600;Valencia:39.4699:-0.3763;Seville:37.3891:-5.9845;Zaragoza:41.6488:-0.8891;Malaga:36.7213:-4.4214;Bilbao:43.2630:-2.9350;Palma:39.5696:2.6502
LK|Sri Lanka|Colombo:6.9271:79.8612;Kandy:7.2906:80.6337
SD|Sudan|Khartoum:15.5007:32.5599
SR|Suriname|Paramaribo:5.8520:-55.2038
SE|Sweden|Stockholm:59.3293:18.0686;Gothenburg:57.7089:11.9746;Malmo:55.6050:13.0038;Uppsala:59.8586:17.6389
CH|Switzerland|Bern:46.9480:7.4474;Zurich:47.3769:8.5417;Geneva:46.2044:6.1432;Basel:47.5596:7.5886
SY|Syria|Damascus:33.5138:36.2765;Aleppo:36.2021:37.1343
TW|Taiwan|Taipei:25.0330:121.5654;Kaohsiung:22.6273:120.3014;Taichung:24.1477:120.6736
TJ|Tajikistan|Dushanbe:38.5598:68.7870
TZ|Tanzania|Dodoma:-6.1630:35.7516;Dar es Salaam:-6.7924:39.2083;Zanzibar:-6.1659:39.2026
TH|Thailand|Bangkok:13.7563:100.5018:Bangkok:10700;Chiang Mai:18.7883:98.9853;Phuket:7.8804:98.3923;Pattaya:12.9236:100.8825
TL|Timor-Leste|Dili:-8.5569:125.5603
TG|Togo|Lome:6.1725:1.2314
TO|Tonga|Nukualofa:-21.1393:-175.2049
TT|Trinidad and Tobago|Port of Spain:10.6549:-61.5019
TN|Tunisia|Tunis:36.8065:10.1815;Sfax:34.7406:10.7603
TR|Turkey|Ankara:39.9334:32.8597;Istanbul:41.0082:28.9784:Istanbul:15500;Izmir:38.4237:27.1428;Antalya:36.8969:30.7133;Bursa:40.1885:29.0610
TM|Turkmenistan|Ashgabat:37.9601:58.3261
TV|Tuvalu|Funafuti:-8.5211:179.1983
UG|Uganda|Kampala:0.3476:32.5825
UA|Ukraine|Kyiv:50.4501:30.5234;Kharkiv:49.9935:36.2304;Odesa:46.4825:30.7233;Lviv:49.8397:24.0297;Dnipro:48.4647:35.0462
AE|United Arab Emirates|Abu Dhabi:24.4539:54.3773;Dubai:25.2048:55.2708:Dubai:3500;Sharjah:25.3463:55.4209
GB|United Kingdom|London:51.5074:-0.1278:England:8900;Manchester:53.4808:-2.2426;Birmingham:52.4862:-1.8904;Edinburgh:55.9533:-3.1883:Scotland:520;Glasgow:55.8642:-4.2518;Liverpool:53.4084:-2.9916;Leeds:53.8008:-1.5491;Bristol:51.4545:-2.5879;Cardiff:51.4816:-3.1791:Wales:360;Belfast:54.5973:-5.9301:Northern Ireland:340
US|United States|New York:40.7128:-74.0060:New York:8300;Los Angeles:34.0522:-118.2437:California:3900;Chicago:41.8781:-87.6298:Illinois:2700;Houston:29.7604:-95.3698:Texas:2300;Phoenix:33.4484:-112.0740:Arizona:1600;Philadelphia:39.9526:-75.1652:Pennsylvania:1600;San Antonio:29.4241:-98.4936:Texas:1500;San Diego:32.7157:-117.1611:California:1400;Dallas:32.7767:-96.7970:Texas:1300;San Jose:37.3382:-121.8863:California:1000;Austin:30.2672:-97.7431:Texas:960;San Francisco:37.7749:-122.4194:California:870;Seattle:47.6062:-122.3321:Washington:750;Denver:39.7392:-104.9903:Colorado:715;Washington:38.9072:-77.0369:District of Columbia:690;Boston:42.3601:-71.0589:Massachusetts:650;Miami:25.7617:-80.1918:Florida:440;Atlanta:33.7490:-84.3880:Georgia:500;Las Vegas:36.1699:-115.1398:Nevada:640;Honolulu:21.3069:-157.8583:Hawaii:350;Anchorage:61.2181:-149.9003:Alaska:290;Detroit:42.3314:-83.0458:Michigan:640;Minneapolis:44.9778:-93.2650:Minnesota:430;New Orleans:29.9511:-90.0715:Louisiana:380
UY|Uruguay|Montevideo:-34.9011:-56.1645
UZ|Uzbekistan|Tashkent:41.2995:69.2401;Samarkand:39.6270:66.9750
VU|Vanuatu|Port Vila:-17.7334:168.3273
VA|Vatican City|Vatican City:41.9029:12.4534
VE|Venezuela|Caracas:10.4806:-66.9036;Maracaibo:10.6427:-71.6125
VN|Vietnam|Hanoi:21.0285:105.8542;Ho Chi Minh City:10.8231:106.6297:Ho Chi Minh City:9000;Da Nang:16.0544:108.2022
YE|Yemen|Sanaa:15.3694:44.1910;Aden:12.7855:45.0187
ZM|Zambia|Lusaka:-15.3875:28.3228
ZW|Zimbabwe|Harare:-17.8252:31.0335;Bulawayo:-20.1325:28.6265
HK|Hong Kong|Hong Kong:22.3193:114.1694:Hong Kong:7400
MO|Macao|Macao:22.1987:113.5439
PR|Puerto Rico|San Juan:18.4655:-66.1057
GL|Greenland|Nuuk:64.1814:-51.6941
XK|Kosovo|Pristina:42.6629:21.1655
NC|New Caledonia|Noumea:-22.2558:166.4505
PF|French Polynesia|Papeete:-17.5516:-149.5585
RE|Reunion|Saint-Denis:-20.8789:55.4481
GU|Guam|Hagatna:13.4745:144.7504
"""


class CountryCityDatabase:
    def __init__(self, user_path=None):
        self.user_path = user_path
        self._countries = {}
        for line in _DATA.strip().splitlines():
            code, name, cities = line.split("|")
            c = self._countries.setdefault(code, Country(code, name))
            for chunk in cities.split(";"):
                f = chunk.split(":")
                c.cities.append(City(f[0], f[1], f[2], f[3] if len(f) > 3 else "",
                                     int(f[4]) * 1000 if len(f) > 4 and f[4] else 0, code))
        for c in self._countries.values():
            c.cities.sort(key=lambda x: _norm(x.name))
        for d in (load_json(user_path, {}) or {}).get("cities", []) if user_path else []:
            try:
                self._add(d["country"], d["name"], d["lat"], d["lon"], d.get("region", ""), d.get("population", 0))
            except (KeyError, ValidationError):
                pass                                          # ignore a damaged line

    # ---- countries
    def countries(self):
        return sorted(self._countries.values(), key=lambda c: _norm(c.name))

    def get_country(self, key):
        """By code ('JP') or name ('japan'), case- and accent-insensitive."""
        k = _norm(key)
        if not k:
            return None
        for c in self._countries.values():
            if _norm(c.code) == k or _norm(c.name) == k:
                return c
        return None

    def search_countries(self, text):
        t = _norm(text)
        hits = [c for c in self._countries.values() if t in _norm(c.name) or t == _norm(c.code)]
        return sorted(hits, key=lambda c: (not _norm(c.name).startswith(t), _norm(c.name)))

    # ---- cities
    def cities(self, country, query=None):
        c = self.get_country(country)
        if not c:
            return []
        q = _norm(query)
        return [x for x in c.cities if not q or q in _norm(x.name)]

    def get_city(self, country, name):
        c, n = self.get_country(country), _norm(name)
        return next((x for x in c.cities if _norm(x.name) == n), None) if c and n else None

    def search_cities(self, text, limit=50):
        """Cities worldwide: names that start with the text first, then bigger cities first."""
        t = _norm(text)
        if not t:
            return []
        hits = [x for k in self._countries.values() for x in k.cities if t in _norm(x.name)]
        hits.sort(key=lambda x: (not _norm(x.name).startswith(t), -x.population, _norm(x.name)))
        return hits[:limit]

    # ---- extending
    def _add(self, country, name, lat, lon, region="", population=0):
        lat, lon = CoordinateValidator.latitude(lat), CoordinateValidator.longitude(lon)
        name = str(name or "").strip()
        if not name:
            raise ValidationError("A city needs a name.")
        code = str(country or "").strip().upper()
        c = self._countries.get(code) or self.get_country(code)
        if c is None:
            c = self._countries[code] = Country(code, code)
        if self.get_city(c.code, name) is None:
            c.cities.append(City(name, lat, lon, region, population, c.code))
            c.cities.sort(key=lambda x: _norm(x.name))
            return True
        return False

    def add_city(self, country, name, lat, lon, region=""):
        """Add one city (validated) and remember it in the user file, if there is one."""
        self._add(country, name, lat, lon, region)
        if self.user_path:
            data = load_json(self.user_path, {}) or {}
            data.setdefault("cities", []).append({"country": str(country).upper(), "name": name, "lat": float(lat),
                                                  "lon": float(lon), "region": region})
            save_json(self.user_path, data)

    def load_geonames(self, path, min_population=0):
        """Import a GeoNames cities file (cities500.txt, cities15000.txt ... tab separated). Returns how many were added."""
        added = 0
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                if len(p) < 9 or (len(p) > 6 and p[6] != "P"):
                    continue
                try:
                    pop = int(p[14]) if len(p) > 14 and p[14] else 0
                    if pop < min_population:
                        continue
                    if self._add(p[8], p[2] or p[1], p[4], p[5], p[10] if len(p) > 10 else "", pop):
                        added += 1
                except (ValueError, ValidationError):
                    continue
        return added
