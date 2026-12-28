"""Built-in ad blocking data (pure Python, no Qt).

Works at once, offline, before any filter list has been downloaded. The downloaded lists (EasyList etc.) add to this.
Only hosts that exist to serve ads / ad measurement are here, never anything a normal page needs for its content
(no googleapis.com, gstatic.com, youtube.com, googlevideo.com ...).
"""

# whole domains: blocked in every context (and every sub-domain of them)
HOSTS = """
doubleclick.net googlesyndication.com googleadservices.com googletagservices.com 2mdn.net
amazon-adsystem.com adnxs.com adsrvr.org criteo.com criteo.net taboola.com outbrain.com
rubiconproject.com pubmatic.com openx.net adform.net casalemedia.com indexww.com 33across.com
bidswitch.net smartadserver.com sharethrough.com teads.tv yieldmo.com triplelift.com contextweb.com
lijit.com sovrn.com mgid.com revcontent.com zemanta.com adition.com gumgum.com adsafeprotected.com
moatads.com doubleverify.com serving-sys.com flashtalking.com innovid.com spotxchange.com spotx.tv
springserve.com tremorhub.com stickyadstv.com fwmrm.net adtechus.com adtech.de adroll.com
quantserve.com quantcount.com scorecardresearch.com rlcdn.com krxd.net bluekai.com demdex.net
agkn.com mathtag.com tapad.com eyeota.net exelator.com sitescout.com simpli.fi adgrx.com adblade.com
bttrack.com btloader.com adzerk.net carbonads.com carbonads.net buysellads.com advertising.com
yieldmanager.com ads.yahoo.com gemini.yahoo.com an.facebook.com static.ads-twitter.com
ads-twitter.com ads-api.twitter.com analytics.twitter.com px.ads.linkedin.com ads.linkedin.com
analytics.tiktok.com ads.tiktok.com business-api.tiktok.com ct.pinterest.com ads.pinterest.com
tr.snapchat.com sc-static.net adsymptotic.com bat.bing.com ad.atdmt.com atdmt.com
cpmstar.com adinplay.com venatusmedia.com playwire.com intergi.com a-ads.com ad-maven.com admaven.com
monetag.com exdynsrv.com exosrv.com realsrv.com adsco.re adspyglass.com trafficstars.com plugrush.com
ero-advertising.com adskeeper.com adskeeper.co.uk lentainform.com ezoic.net ezodn.com ezojs.com
adthrive.com monumetric.com snigelweb.com adnuntius.com adhigh.net rhythmone.com unrulymedia.com
1rx.io yldbt.com kargo.com nextmillmedia.com onetag-sys.com adkernel.com richaudience.com
scripts.mediavine.com exchange.mediavine.com video.mediavine.com contextual.media.net media-net.com
popads.net popcash.net propellerads.com adsterra.com clickadu.com exoclick.com juicyads.com
trafficjunky.com onclkds.com onclickads.net adcash.com hilltopads.net highperformanceformat.com
""".split()

# url patterns (Adblock syntax)
URL_RULES = """
||adservice.google.
||google.com/pagead/
||google.com/ads/ga-audiences
||google.com/ads/measurement
||youtube.com/api/stats/ads
||youtube.com/api/stats/atr
||youtube.com/pagead/
||youtube.com/ptracking
||youtube.com/get_midroll_info
||youtube.com/youtubei/v1/player/ad_break
||ads.$third-party
||adserver.$third-party
||adservice.$third-party
||adsystem.$third-party
/adsbygoogle.js
/pagead/js/
/pagead/ads
/pagead/id
/pagead/viewthroughconversion
/gampad/ads
/show_ads.js
/show_ads_impl
""".split()

# page elements that are ad boxes (also hides the empty frame a blocked ad leaves behind)
COSMETIC = """
ins.adsbygoogle
.adsbygoogle
ins[data-ad-status]
[data-ad-client]
[data-ad-slot]
[id^="google_ads"]
[id^="aswift_"]
[id^="div-gpt-ad"]
[id^="google_ads_iframe"]
.google-auto-placed
iframe[src*="doubleclick.net"]
iframe[src*="googlesyndication.com"]
iframe[src*="adservice.google"]
iframe[src*="amazon-adsystem.com"]
iframe[src*="taboola.com"]
iframe[src*="outbrain.com"]
iframe[src*="adnxs.com"]
.ad-slot
.ad-unit
.ad-container
.ad-wrapper
.ad-placeholder
.advertisement
.ad-banner
#taboola-below-article-thumbnails
[id^="taboola-"]
[id^="outbrain_widget"]
.OUTBRAIN
.trc_rbox_container
""".split("\n")


def rules_text():
    out = ["! Simple Browser built-in ad network list (works offline, always on with filtering)"]
    out += [f"||{h}^" for h in HOSTS]
    out += URL_RULES
    out += [f"##{c}" for c in COSMETIC if c.strip()]
    return "\n".join(out) + "\n"
