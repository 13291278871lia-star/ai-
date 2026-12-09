#!/usr/bin/env python3
"""Run the local MVP at http://127.0.0.1:4175.

HOST defaults to loopback for local use. For an internal pilot only, set
HOST=0.0.0.0 and share the host machine's private LAN address. The app has
no login by design in this mode, so it must not be exposed to the public
internet.
"""

import io
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
import zipfile
from functools import lru_cache
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from urllib.request import Request, urlopen

try:
    from opencc import OpenCC
    _S2T = OpenCC("s2hk")
except Exception:  # pragma: no cover - fallback keeps the local server usable
    _S2T = None

import irr_model
from proposal_parse import parse_proposal

# 所有路径都基于本文件所在目录，不再依赖"从哪个目录启动"。
SITE_ROOT = Path(__file__).resolve().parent

# 资料库白名单：前端传 key（tax/health）或目录名都可以，其余一律拒绝。
LIBRARY_DIRS = {
    "tax": "01_友扣稅",
    "health": "02_AIA健康系列",
    "term": "03_定期壽險",
    "medical": "04_醫療",
    "criticalIllness": "05_危疾",
    "severityHealth": "06_嚴重程度健康保障",
    "personalAccident": "07_個人意外",
    "universalLife": "08_萬用壽險",
    "wholeLifeSavings": "09_終身壽險及儲蓄壽險",
    "investmentLinked": "10_投資相連計劃",
    "disability": "11_傷殘",
    "personalProperty": "12_個人財物保險",
}

# proposal 里没有汇率时的兜底值。面向客户的 PPT 会用到它，请定期核对，
# 也可以用环境变量 DEFAULT_FX 覆盖。
DEFAULT_FX = float(os.environ.get("DEFAULT_FX", "6.8"))

# 正式理賠案例問卷；只讀取正式資料，測試提交會在服務端排除。
CLAIMS_CASES_URL = os.environ.get(
    "CLAIMS_CASES_URL", "https://jyjrz6t9dc.coze.site/api/cases"
)
CLAIMS_SITE_ROOT = "https://jyjrz6t9dc.coze.site"
_claims_cache = {"at": 0.0, "cases": []}
_claims_lock = threading.Lock()

# 正式簽單案例問卷；只向前端提供已脫敏、適合內部培訓的欄位。
SIGNING_CASES_URL = os.environ.get(
    "SIGNING_CASES_URL", "https://bn2295wybx.coze.site/api/cases"
)
SIGNING_SITE_ROOT = "https://bn2295wybx.coze.site"
_signing_cache = {"at": 0.0, "cases": []}
_signing_lock = threading.Lock()
SIGNING_TRANSCRIPTS_FILE = SITE_ROOT / "assets" / "case-cache" / "signing-case-transcripts.json"
SIGNING_CASE_CACHE_FILE = SITE_ROOT / "assets" / "case-cache" / "signing-cases.json"
CLAIMS_CASE_CACHE_FILE = SITE_ROOT / "assets" / "case-cache" / "claim-cases.json"
# The installed workbench is self-contained by default. Set
# WORKBENCH_DATA_MODE=remote when an administrator explicitly wants to pull
# fresh questionnaire data from the two external form services.
WORKBENCH_DATA_MODE = os.environ.get("WORKBENCH_DATA_MODE", "local").strip().lower()

# 語音案例的人工校訂稿。原始錄音轉寫仍保留在問卷後台；工作台只展示
# 去除口頭禪、重複字及辨識雜訊後的書面版本，避免改變個案事實。
_SIGNING_EDITORIAL_OVERRIDES = {
    "case_1796373142680_du5n8": {
        "caseSummary": "客戶為年輕單身／新婚人士，投保前沒有其他保障，主要考慮醫療保障。客戶表示目前未感到有迫切需要，並以時機尚未成熟及暫時不認為自己需要為主要顧慮，個案暫未完成投保。",
        "advice": "當客戶尚未感受到保障需要時，不宜急於促成。可先了解其生活階段、健康及家庭責任，提供必要而易於理解的資料，並在取得同意後持續保持聯繫；待客戶出現明確需要時，再重新進行需要分析。",
    },
    "case_1796372835368_pdm00": {
        "caseSummary": "客戶為年輕女性，投保前沒有其他保障，主要考慮醫療保障。客戶本身已意識到保障需要，並擔心患病後缺乏保險支援；雙方在一次會面後完成投保。",
        "advice": "客戶已有明確需要時，代理人應先確認保障缺口、預算及客戶對條款的理解，再清晰推進投保程序。即使客戶希望即時投保，也應確保決定出於自願，避免以壓力促成簽單。",
        "stages": {
            "before": "客戶為年輕女性，投保前沒有其他保障，主要考慮醫療保障；個案資料顯示雙方於一次會面後完成投保。",
            "duringNeed": "客戶擔心日後患病時沒有保險支援，因此開始正視醫療保障需要。",
            "duringObjection": "客戶沒有提出明確產品異議。原始資料將其描述為較容易拖延，因此會面時需要確認其真正顧慮及決定時間。",
            "signResult": "成功簽單。"
        },
    },
    "case_1796372407312_tn862": {
        "caseSummary": "客戶為46至55歲、子女已成年的新客戶，已有其他公司的危疾及醫療保障，今次主要考慮儲蓄／年金安排。個案重點是以真誠態度了解客戶，再以專業方式說明方案，雙方於一次會面後完成投保。",
        "advice": "面對已有其他保障的客戶，可先盤點現有保單及退休或資金安排，再針對缺口討論儲蓄／年金方案。直接面談有助了解客戶的真正需要，但仍應以客戶可核實的資料、預算及承擔能力為基礎作出建議。",
    },
    "case_1796113631860_q4cjz": {
        "caseSummary": "客戶是一名企業主，透過朋友介紹認識代理人。雙方共見面三次：首次在飯局認識，第二次沒有主動談及保險，第三次相約打球時，客戶因本身有需要並認同代理人的真誠態度，開始正式討論儲蓄安排。深入交流後，代理人了解到女方希望增加個人安全感，並擔心夫妻共同累積的資產日後在家庭成員之間分配失衡。客戶比較內地與香港保險的差異後完成投保。",
        "advice": "家庭成員來自不同婚姻關係時，資產安排往往涉及配偶、前段婚姻子女及現有子女。代理人可以先了解客戶真正擔心的分配問題，但不應根據非正式或酒後談話立即推銷；應另約正式會面，確認客戶意願、資產來源和家庭安排，再配合法律及稅務專業意見討論合適方案。",
        "stages": {
            "before": "客戶是一名企業主，由朋友介紹認識代理人。雙方共見面三次：第一次在飯局認識；第二次代理人沒有主動談及保險，但介紹人已讓客戶知道代理人的工作；第三次相約打球時，客戶因本身有保障需要，加上認同代理人的真誠態度，願意進一步商談。",
            "duringNeed": "從交談中，代理人了解到女方缺乏安全感。丈夫是第二段婚姻，過往育有兩名女兒；女方是第一段婚姻，育有兩名兒子。她擔心夫妻共同累積的資產日後會較多分配給丈夫前段婚姻的女兒，因此希望另外累積一筆由自己掌握的資金。",
            "duringObjection": "客戶主要顧慮是夫妻共同累積的資產日後可能分配給丈夫前段婚姻的女兒。代理人是在一次非正式飲宴中聽到這項想法，當時沒有立即深入追問或推銷，準備待客戶正式考慮加保時，再另找合適時間確認需要並討論安排。",
            "duringSigning": "討論過程中，客戶進一步了解香港保險與原有內地保單的差異，對香港方案的信任有所增加，最終完成投保。",
            "after": "客戶來港期間，代理人會陪同熟悉香港及安排活動。客戶投保後曾主動向朋友分享經驗；目前尚未形成轉介成交，但代理人預期在持續服務及建立更長期關係後，仍有轉介機會。",
        },
    },
    "case_1796111242909_no2bw": {
        "caseSummary": "客戶由朋友介紹，主動加代理人的微信並查詢公司產品。客戶喜歡股票投資，討論時一直集中比較回報率，對保險的保障功能沒有清晰概念。代理人當時入行不久，未能把話題由短期回報帶回家庭需要及保障目的，最終沒有完成投保；其後仍在節日問候及送上小禮物，但客戶沒有回覆。",
        "advice": "保險與股票的用途不同。當客戶只比較回報率時，代理人不應在同一指標上反覆爭論，而應先確認客戶要解決的是投資增值、家庭保障、退休現金流，還是其他需要；若客戶的目標純屬高風險投資回報，也應如實說明保險方案未必適合。會談前可列出關鍵問題，掌握討論主線。",
        "stages": {
            "before": "客戶由朋友介紹，主動加代理人的微信並查詢公司產品。",
            "duringNeed": "雙方討論了較長時間。客戶喜歡股票投資，對保障概念不清晰，主要關注產品回報率。",
            "duringObjection": "客戶認為回報率未達預期。代理人當時入行不久，未能把討論由回報比較帶回保障需要，也未能有效回應這項異議。",
            "after": "個案未能成交。代理人其後仍在節日問候客戶並送上小禮物，但客戶沒有回覆。",
            "signResult": "未簽單。主要原因是雙方一直停留在回報率比較，未能重新釐清產品目的及客戶真正需要。",
        },
    },
    "case_1796110966215_ktra7": {
        "caseSummary": "客戶由好友介紹，本身有儲蓄及年金需要，因此請朋友轉介保險代理人。客戶的資金在內地，會面時提出如何把資金轉到香港，以及公司產品內容等多項問題。代理人因剛入行且事前準備不足，部分問題未能準確回答；客戶其後比較其他公司方案，跟進約三個月後失去聯絡，最終未能簽單。",
        "advice": "朋友介紹並不代表一定成交。會面前應了解客戶背景、資金所在地及可能涉及的跨境安排，並準備產品條款、合規匯款方式和常見問題。不能確定的內容應明確表示需要向公司查證，切勿猜測或提供不準確答案；會後再以正式資料補充。",
        "stages": {
            "before": "客戶由代理人的好友介紹。",
            "duringNeed": "客戶本身有儲蓄及年金需要，因此請朋友轉介保險代理人進一步了解。",
            "duringObjection": "由於客戶的資金在內地，他提出如何把資金轉到香港，以及公司產品內容等多項問題。客戶亦希望比較其他公司方案。",
            "after": "代理人起初因為是好友介紹，過早判斷個案能夠成交；但會面準備不足，部分問題未能準確回答。持續跟進約三個月後，客戶不再回覆。",
            "signResult": "未簽單。個案反映轉介關係不能代替充分準備和準確的產品說明。",
        },
    },
    "case_1796110771297_floc6": {
        "caseSummary": "客戶是代理人認識多年的朋友。代理人入行後主動聯絡，討論危疾及儲蓄安排。客戶來港準備簽單時，提到家人已在另一家保險公司投保，因此需要重新考慮。經比較後，客戶認為本公司的方案較符合需要，數日後決定完成投保。由於資金在內地，其後約用半個月處理合規的跨境付款及保費繳交。",
        "advice": "熟人客戶在簽署前仍可能受到家人意見或其他公司方案影響。應讓客戶有時間重新比較，並以正式條款說明方案差異，不應把成交只歸因於產品優勢。涉及內地資金來港及繳付保費時，必須遵守外匯、銀行及公司規定，不可代客安排不合規的資金轉移。",
        "stages": {
            "before": "客戶是代理人認識多年的朋友。代理人入行後主動聯絡，開始討論保障及儲蓄需要。",
            "duringSigning": "客戶來港後才提到家人已在另一家保險公司投保，因此需要再考慮數日。經比較後，客戶認為本公司的危疾及儲蓄方案較符合需要，最終完成投保。",
            "after": "客戶的資金在內地，其後約用半個月按照相關要求處理跨境付款及保費繳交。",
        },
    },
    "case_1795590453395_7soj2": {
        "caseSummary": "客戶是一名香港企業主，代理人在疫情期間透過陌生客戶名單認識他。客戶原有多份保單，但舊代理人較少聯絡；代理人完成全面保單檢視後，逐步接手跟進。客戶其後介紹公司同事安排醫療及危疾保障，也為姪女增加儲蓄保單，並繼續考慮大額人壽及保單融資安排。客戶最重視長期服務、企業現金流的靈活性，以及日後把資產較平均地分配給家人和姪女。",
        "advice": "陌生市場取得的客戶同樣可以發展成長期服務關係，關鍵是持續保單檢視和實際跟進，而不是名單來源。服務企業主時，應同時了解現金流、保單提取或貸款需要及資產分配目標；大額人壽和保單融資涉及利率、抵押及市場風險，必須按正式文件和公司規定清楚說明。",
        "stages": {
            "before": "代理人在疫情期間透過陌生客戶名單認識這名香港企業主。客戶原有多份保單，但舊代理人很少聯絡；代理人完成保單檢視後，逐步接手跟進。客戶其後介紹全公司同事，其中兩人需要醫療及危疾保障，代理人已協助處理。去年保單檢視時，客戶亦為姪女增加一份儲蓄保單；現時仍在研究大額人壽及保單融資安排。",
            "duringNeed": "客戶最關心長期服務，因為過往曾遇到代理人在簽單後停止跟進。作為企業主，他亦重視現金流，需要了解保單在有資金需要時可如何提取或運用。客戶已婚但沒有子女，家庭生意主要由他負責，因此亦希望規劃如何把資產較平均地分配給家人和姪女。",
        },
    },
    "case_1795576389878_l58fa": {
        "caseSummary": "客戶是由朋友介紹的高淨值新客戶，已有部分保障，並同時考慮危疾、醫療及人壽安排。錄音重點指出，客戶關注如何把資產配置到香港，以及家庭責任、按揭和資產傳承等問題。個案經過三個月以上跟進，期間客戶需要與家人商量並比較其他公司方案，最終完成投保。",
        "advice": "與高淨值客戶討論人壽保障時，可先量化家庭日常開支、按揭負擔及主要收入來源中斷後的影響，再討論資產傳承需要。錄音亦提及內地稅務政策，但相關政策及客戶稅務責任必須以當時法規和專業意見為準，不應把尚未確定的政策當作既定事實。",
    },
    "case_1795505110625_ztb1l": {
        "caseSummary": "客戶是代理人大學時期認識的朋友，雙方多年沒有聯絡。重新見面後，代理人先了解客戶現有保障，發現客戶已有儲蓄及醫療安排，但欠缺意外保障。客戶起初擔心代理人入行不久後便離開；代理人說明入行原因、選擇公司的考慮及長期服務打算，並以真誠態度建立信心，最終在同一次會面完成投保。",
        "advice": "重新接觸多年未見的朋友時，先從近況和保障盤點開始，不要預設一定成交。若客戶對新人代理人的持續服務有疑慮，可清楚交代入行原因、公司的服務渠道及自己的跟進安排；即使保費不高，仍要完成正式需要分析及保單講解。",
        "stages": {
            "before": "客戶是代理人大學時期認識的朋友，畢業後多年沒有聯絡。代理人得知客戶在香港生活後主動邀約，原意是聚舊；談話中發現客戶保險意識較高，已有儲蓄及醫療保障，但尚未安排意外保障。",
            "duringNeed": "代理人先分享自己的近況，再了解客戶已有的保障配置。盤點後確認意外保障仍有缺口，因此集中討論這項需要。",
            "duringObjection": "客戶主要擔心代理人會否短期入行後便離開。代理人說明加入保險行業及選擇公司的原因，亦交代自己的長期發展想法；客戶本身已有同公司的產品，對公司亦有一定信心。",
            "duringSigning": "會面前沒有預設即時成交；在確認保障缺口並回應服務疑慮後，客戶於同一次會面完成投保。",
            "after": "保單簽發後，代理人再次約見客戶作保單講解，並持續回應疑問。客戶暫未作出轉介，錄音提到日後可能再了解危疾保障。",
        },
    },
    "case_1795504672621_6bmhg": {
        "caseSummary": "客戶是現有客戶，也是代理人朋友的弟弟，早年已有一份儲蓄保單，其後亦補充了個人健康保障。客戶結婚並迎來新生兒後，主動查詢適合孩子的危疾、醫療及教育儲蓄安排。由於代理人早前已說明新生兒出生後應檢視的保障，客戶很快確認產品方向及預算，最終一次完成六份保單。",
        "advice": "客戶尚未進入下一個人生階段時，可以提前提醒可能出現的保障需要，但不應造成壓力。待結婚、生育或轉職等情況真正發生後，再按實際家庭結構、預算及已有保障重新分析。若一次辦理多份保單，應預先交代所需文件、程序和時間，改善客戶體驗。",
        "stages": {
            "before": "客戶是現有客戶，也是代理人朋友的弟弟。其父親多年前已為他安排儲蓄保單；客戶其後亦在代理人協助下完善了自己的健康保障。結婚並迎來新生兒後，家庭需要出現新的變化。",
            "duringNeed": "客戶早前處理個人健康保障時，代理人已提醒他在孩子出生後應盡快檢視醫療、危疾及教育資金需要。孩子出生後，客戶因此主動聯絡代理人，要求為孩子安排健康保障及教育儲蓄。",
            "duringObjection": "錄音未提及明顯異議。",
            "duringSigning": "客戶主動詢問適合孩子的產品及是否有更新方案。代理人按家庭情況說明選項；客戶約用一星期確認預算，簽單過程順利。",
            "after": "客戶一次辦理六份保單。代理人事前已說明簽署流程和預計時間，因此整體行程較順暢。客戶其後向朋友分享良好體驗，並表示願意在合適時作轉介。",
        },
    },
    "case_1795504308069_jqlb9": {
        "caseSummary": "客戶是代理人的前同事，希望為年幼子女補充危疾保障。孩子在內地投保時被要求覆查眼部及心臟情況，客戶不希望一歲孩子接受過多檢查，因此同時了解香港方案。代理人說明兩地計劃在疾病定義、多次賠償及核保流程上的差異，並以實際個案和條款協助比較。香港核保其後只要求心臟相關檢查，孩子最終獲正常承保。",
        "advice": "客戶比較不同地區的危疾計劃時，應以正式條款、疾病定義、賠償次數及核保要求作客觀說明。不可預先保證毋須體檢或一定承保；可先提交資料，待公司核保後再按實際要求安排檢查。面對客戶信任的其他代理人，也應保持專業並讓客戶充分比較。",
        "stages": {
            "before": "客戶是代理人的前同事，希望為孩子投保危疾保障。孩子在內地申請時被要求覆查眼部及心臟情況，客戶認為一歲孩子接受眼科檢查較為困難，因此希望了解香港的核保安排。",
            "duringNeed": "代理人說明香港危疾計劃在多次賠償、額外保障及疾病定義等方面與內地計劃可能存在差異，客戶因而願意進一步比較。",
            "duringObjection": "客戶擔心日後理賠，亦非常信任內地的原有代理人，因此會把香港方案交由對方比較。代理人以正式資料及身邊案例回應，而沒有否定對方建議。",
            "duringSigning": "代理人建議先提交申請，若公司要求補充健康資料或檢查，再按核保通知處理。香港核保沒有要求眼部檢查，但仍要求心臟相關覆查；客戶能接受這項安排，孩子最後獲正常承保。",
            "after": "保單完成後，代理人再次講解保障內容。客戶其後迎來第二名孩子，並表示會繼續了解相關保障。",
        },
    },
    "case_1795503678721_xncu7": {
        "caseSummary": "客戶夫婦於2024年來港，只有公司團體醫療，並透過朋友介紹認識代理人。他們擔心香港醫療費用及健康問題會影響承保，也同時比較其他公司方案。代理人先進行需要分析，再說明團體醫療的限制及個人保障需要。由於客戶健康申報項目較多，申請歷時約兩個月，期間亦跨過生日，導致自願醫保按新年齡計算保費；代理人持續匯報進度並完成跟進，最終成功投保。",
        "advice": "健康申報較複雜時，應在正式申請前盡早收集完整病歷、檢查報告及用藥資料，並預留核保時間。錄音特別提醒，自願醫保未必可以追溯至生日前生效，跨越生日可能影響保費；必須按產品和公司規則向客戶預先說明，不能把流程拖到最後。",
        "stages": {
            "before": "客戶夫婦於2024年來港。客戶由代理人的親友介紹；介紹人雖未投保，但雙方一直保持良好關係。客戶夫婦只有公司團體醫療，希望找一名可靠的代理人了解香港保障。",
            "duringNeed": "第一次會面以了解家庭、工作、健康及現有團體醫療為主，沒有立即介紹產品。代理人其後分析香港醫療環境、醫療費用，以及太太沒有工作和團體醫療時可能面對的保障缺口。",
            "duringObjection": "客戶擔心理賠，亦認為自己有多項健康問題，可能被拒保；同時會比較其他公司方案。代理人逐項分析團體醫療的保障限制和個人醫療需要，並說明自己的服務方式，以建立信任。",
            "duringSigning": "客戶提供的健康報告涉及多項申報，單次處理時間較長，整個核保過程約兩個月。申請跨過客戶生日，自願醫保不能按原年齡追溯計算，客戶曾對保費變化表示不滿。代理人持續解釋並回報進度，最終完成投保。",
            "after": "保單簽發後，代理人重新講解保單及相關健康計劃的使用方法，並回訪客戶的服務體驗。客戶表示體驗良好，日後如身邊有人有需要會考慮轉介；太太亦可能另行了解保障。",
        },
    },
    "case_1795503078829_drcp7": {
        "caseSummary": "客戶是代理人父親的生意合作夥伴，因看到代理人分享公司銀行帳戶相關資訊而主動聯絡，之後延伸至儲蓄及年金需要。客戶主要查詢回本時間、產品性質及中途提取的影響。雙方分三次會面完成需要分析、方案說明及簽署；保單完成後，代理人亦協助處理銀行帳戶問題。客戶其後介紹三名生意合作夥伴，並均完成投保。",
        "advice": "服務企業主或自僱客戶時，可從對方正在處理的實際問題切入，但應把銀行、保險及其他服務的責任範圍分開說明。持續分享專業資訊有助建立聯繫；正式討論儲蓄方案時，仍須清楚交代回本時間、提取安排及中途提取的影響。",
        "stages": {
            "before": "客戶是代理人父親的生意合作夥伴。客戶看到代理人在社交平台分享公司銀行帳戶相關內容後主動聯絡，雙方因此展開對話，並進一步談及保險需要。",
            "duringNeed": "錄音沒有提供獨立的需要分析內容；個案主要從公司銀行帳戶問題延伸至儲蓄及年金安排。",
            "duringObjection": "客戶主要查詢何時回本、產品的性質、是否可以中途提取，以及提取後對保單價值的影響。",
            "duringSigning": "第一次會面完成需要分析，第二次作方案說明，第三次完成簽署，過程順利。",
            "after": "保單簽發後，代理人安排保單講解，亦協助客戶處理公司銀行帳戶問題。客戶其後介紹三名生意合作夥伴，並均完成投保。",
        },
    },
    "case_1795502828935_r2psn": {
        "caseSummary": "客戶是代理人求學時期認識多年的朋友，也是代理人的第一名客戶。代理人入行後主動向身邊朋友說明職業轉變、入行原因及選擇公司的考慮，因而成功約見。客戶三十歲出頭，已有數年資產累積並開始考慮提早退休；代理人以退休目標切入，準備不同預算的儲蓄方案，客戶按自身承擔能力選擇後完成投保。",
        "advice": "新人可讓身邊的人知道自己的職業轉變及服務方向，並清楚說明入行原因，但不應以人情推動成交。會面時仍要從客戶的實際目標、時間及預算出發，提供清晰選項，讓客戶自行決定。",
        "stages": {
            "before": "客戶是代理人求學時期認識多年的朋友，也是代理人的第一名客戶。代理人入行後主動向身邊朋友說明職業轉變、入行原因及選擇公司的考慮，因而打開話題並成功約見。",
            "duringNeed": "客戶三十歲出頭，已累積資產兩至三年，開始考慮提早退休。代理人與客戶梳理期望的退休生活，再把目標轉化為儲蓄及現金流安排。",
            "duringSigning": "第一次會面完成基本需要分析並確認方向；第二次會面提供兩至三個不同預算的方案。客戶按自己的預算作出選擇，簽署過程順利。",
            "after": "保單簽發後，代理人再次講解保障、日後提取流程及大約金額，並詢問客戶身邊是否有人需要相關資訊。客戶其後成為轉介來源之一。",
        },
    },
    "case_1795422567872_nm970": {
        "caseSummary": "客戶接近退休，現時一直享有公司醫療保障。過往保單檢視時，代理人曾先安排儲蓄，為退休後的醫療開支預留資金。客戶近期認為內地醫療費用較低，退休後可考慮到內地求醫，因此不打算購買完整醫療計劃。代理人改為聚焦客戶最擔心的癌症藥物開支，說明以癌症保障補充自費藥物費用的方案，回應醫院範圍疑問後完成投保。",
        "advice": "接近退休的客戶可能因公司醫療即將終止、年齡增長及保費上升而重新評估保障。若客戶不接受完整醫療計劃，可先了解其最擔心的風險，再討論較集中的保障方案；醫院網絡、藥物保障及內地醫療安排必須按正式條款逐項核實。",
        "stages": {
            "before": "客戶一直享有公司醫療保障，因此過往認為退休前毋須另購個人醫療。代理人曾在保單檢視時先安排儲蓄，目的是在客戶退休後為醫療開支預留資金。近期客戶表示內地醫療條件及費用具有吸引力，將來有需要時可考慮到內地求醫。",
            "duringNeed": "客戶認為內地一般檢查及醫療費用較低，因此覺得在香港購買完整醫療保障的成本較高。代理人進一步指出，癌症標靶藥及其他自費藥物仍可能帶來較大支出，因而把討論集中在癌症藥物保障。",
            "duringObjection": "客戶疑問是計劃為何主要保障政府醫院的藥物，而不是私家醫院。代理人說明部分私家與公營醫院可能使用相同藥物，但診金、處方及保障資格仍有差異；最終保障範圍須以保單條款、指定醫院及藥物清單為準。",
            "duringSigning": "回應政府醫院及藥物保障範圍的疑問後，客戶沒有再提出其他主要異議，簽署過程順利。",
        },
    },
    "case_1795420154335_ah2cl": {
        "caseSummary": "客戶年逾56歲，希望逐步把資產分配給太太、長女及年幼兒子，並已為家人安排多份儲蓄計劃。深入溝通後，代理人發現客戶最關心的是年幼兒子日後能否獲得足夠照顧，因此把討論重點由一般儲蓄轉到以太太為受保人、兒子為受益人的人壽安排。客戶理解保單角色及用途後仍未完成投保，本案繼續跟進。",
        "advice": "客戶表面提出的是資產分配，真正關注的可能是某名家庭成員的長期照顧。應透過提問確認優先次序，並用簡單關係圖說明保單持有人、受保人及受益人的分別。若改用另一個產品方案，只需清楚交代新方案的保障、保費及限制，不應隱瞞兩者差異。",
        "stages": {
            "before": "客戶因年齡漸長，希望開始為家人分配資產，計劃分別為太太、長女及年幼兒子安排儲蓄。除儲蓄外，代理人亦提出以太太為受保人的人壽安排，目的是為年幼兒子預留額外保障。",
            "duringNeed": "代理人比較儲蓄與人壽安排的功能，說明一筆過供款方案可提供較高的即時保障，亦可按保單條款預先安排日後分配。客戶較關心自己能否活到八、九十歲，因此特別重視較早期可確定的保障。",
            "duringObjection": "客戶認為已為太太安排儲蓄，沒有需要再為她購買保險。代理人重新說明太太是受保人，而兒子是主要受益安排的對象，讓客戶理解方案目的是保障其最關心的年幼兒子，而非單純增加太太的儲蓄。",
            "signResult": "客戶尚未完成投保，本案仍在跟進。",
        },
    },
    "case_1795419554087_76vhk": {
        "caseSummary": "客戶由朋友介紹，希望為內地家人補充危疾及醫療保障，並同時比較其他公司的危疾方案。代理人發現單純比較危疾回報並沒有明顯優勢，因此改為從整體保障範圍及家庭醫療負擔切入，在既定預算內調整危疾保額，並加入較集中的癌症保障，使保障組合更貼近客戶需要，最終完成投保。",
        "advice": "沒有任何計劃在所有指標上都優於市場。客戶比較方案時，先確認他最重視的是回報、保障額、保障範圍還是保費，再按需要調整組合。比較其他公司時應使用正式資料，客觀說明差異，不應貶低對方或只選擇有利數字。",
        "stages": {
            "duringSigning": "客戶提供了其他公司的計劃書作比較。代理人檢視後認為，單以危疾計劃的回報比較並沒有明顯優勢，因此把重點轉到整體保障：在預算內略為降低危疾保額，並加入癌症保障，以擴大可應付的醫療風險。客戶接受調整後完成投保；所有保障內容仍以正式保單條款為準。",
        },
    },
    "case_1795159638952_nhwdu": {
        "caseSummary": "客戶原由現有客戶介紹，家庭已有儲蓄及醫療保障，長女亦已投保危疾保障。保單檢視時，代理人用保障表列出住院、意外、危疾、人壽及儲蓄項目，讓客戶清楚看到兩名較年幼子女仍缺少危疾保障。客戶同時比較內地方案；代理人按客戶過往選擇香港醫療保障的考慮，並以雙方計劃資料作客觀比較，最終完成投保。",
        "advice": "遇到其他代理人同場或客戶比較不同地區方案時，不必爭辯或貶低對方。可主動交換計劃資料，集中說明保障範圍及差異，讓客戶自行判斷；保持耐性和專業態度，本身亦是客戶評估服務的重要部分。",
        "stages": {
            "before": "客戶由現有客戶介紹，育有三名子女。過往三名子女已分別安排儲蓄及醫療保障，長女亦已投保危疾保障。",
            "duringNeed": "保單檢視時，代理人以試算表分項列出住院、意外、危疾、人壽及儲蓄保障；已有保障填上內容，沒有的項目保留空白，讓客戶直觀看到缺口。檢視後發現兩名較年幼子女仍未有危疾保障，代理人再說明醫療保障主要應付醫療費用，而危疾保障可補充患病期間的生活開支需要。",
            "duringObjection": "客戶在內地亦接觸其他代理人，希望比較內地危疾計劃。代理人同意查看對方資料，並請客戶回想當初選擇到香港投保醫療保障的原因，包括對理賠、保障範圍及子女日後海外升學的考慮；其後再以雙方計劃資料比較多次賠償、保額及現金價值等項目。",
            "duringSigning": "一次會面中，客戶邀請內地代理人一同出席。面對對方積極介紹及比較，代理人沒有爭辯或批評，而是建議雙方交換計劃資料，讓客戶更全面了解各自特點。",
        },
    },
    "case_1795159055063_zd0uh": {
        "caseSummary": "客戶由朋友轉介，是代理人早期服務的內地客戶，過往已為兩名子女安排理財計劃。兒子其後到美國讀書，客戶遇到由內地向美國支付學費不便的問題。代理人從這項日常需要切入，提出以香港帳戶接收每月派息、再支付海外學費的安排；在回應客戶對美股及市場波動的疑慮後完成投保。",
        "advice": "客戶的保險及理財需要，往往藏在日常生活正在處理的問題中。持續聯繫時可多了解家庭、升學及資金使用情況，再按實際需要討論方案；涉及投資表現、派息或身故保障時，必須清楚說明並提示相關數值及條款以正式文件為準。",
        "stages": {
            "before": "客戶由一名在內地經商的朋友介紹，是代理人早期服務的內地客戶。過往客戶已為兩名子女安排理財計劃，雙方其後一直保持聯繫。",
            "duringNeed": "兒子長大後到美國讀書，客戶提到由內地向美國支付學費手續繁複，亦受每年換匯及匯款額度影響。代理人因而提出派息基金方案，讓派息先累積在香港帳戶，再按需要由香港支付美國學費。",
            "duringObjection": "客戶對美股不熟悉，也擔心金融危機及市場波動。代理人說明派息可能波動，並按當時方案介紹持續派息及相關身故保障安排；客戶較重視錄音中提及的身故保障部分。具體保障仍須以正式計劃文件為準。",
        },
    },
    "case_1795158570766_bkekz": {
        "caseSummary": "客戶持歐洲護照，長期在內地及澳門工作，現時因僱主未提供醫療保障而自行投保。保單檢視發現現有醫療保障設有上限，危疾保障亦較少；客戶因年齡、保費及對身故賠償用途的看法，不接受原先的危疾方案。代理人其後改為討論保費較低、癌症保障較集中的方案，較切合客戶最擔心癌症醫療開支的需要，最終完成投保。",
        "advice": "處理持外國護照、在不同地區居住或工作的客戶時，護照、居住地及工作地均可能影響可投保產品和保費加費。錄音亦提到過往曾在簽單後才收到加費要求，因此提交前應向公司反覆核實資格、限制及加費，並把確認結果清楚記錄。",
        "stages": {
            "before": "客戶是歐洲人，過去十多至二十年在內地及澳門工作，現於澳門任職；太太是內地人。因現時僱主沒有提供醫療保障，客戶早前已自行投保住院醫療。",
            "duringNeed": "保單檢視時，代理人發現客戶除醫療保障外，其他保障較少。現有醫療計劃因護照及居住地等條件受到產品選擇和保障上限限制，因此需要重新評估醫療及危疾缺口。",
            "duringObjection": "客戶五十多歲，認為自己健康，覺得危疾保費較高、保障槓桿較低；他亦認為若自己沒有患病，日後轉為身故賠償對其家庭安排吸引力有限。代理人因而改為討論較集中於癌症、保費和保障額較符合其考慮的方案。",
        },
    },
    "case_1795158091597_f07uf": {
        "caseSummary": "客戶由父親介紹，家庭原已為女兒安排危疾及教育儲蓄，夫婦亦有醫療和危疾保障。多次保單檢視後，代理人發現夫婦自身的退休保障仍有缺口；再從客戶的內地業務、出口環境及收入持續性切入，把計劃定位為以時間累積的額外退休資金。客戶接受概念後，按錄音以每年100,000美元、供款五年的安排完成投保。",
        "advice": "現有客戶也需要定期檢視，因為持續服務是建立信任的重要過程。先把原有保單跟進好，讓客戶了解代理人的責任心和服務方式，再討論下一步需要；說明方案時可用摘要表配合正式計劃書，逐項核對供款及指定年齡的退保價值。",
        "stages": {
            "before": "客戶由父親介紹。家庭早前已為女兒安排危疾保障及教育儲蓄，夫婦亦各有醫療及危疾保障；經數次保單檢視和接觸後，雙方逐步建立信任。",
            "duringNeed": "檢視後發現夫婦自身的退休保障仍有缺口。客戶家庭及生意資產較充裕，起初對一般退休話題不太擔心；代理人其後了解其內地業務、對美國出口及貿易環境，並把計劃說明為一項放在一旁、以時間增值的配置，日後可補充基本生活開支。",
            "duringSigning": "代理人先以試算表及簡報摘要說明，不直接讓客戶閱讀整份計劃書。簽單時再把摘要與正式計劃書逐項核對，包括五年供款、每年100,000美元，以及60、70及80歲等節點的退保價值，確認與早前討論一致後完成簽署。",
        },
    },
    "case_1795157509500_cd5ku": {
        "caseSummary": "客戶七十多歲，屬第二段婚姻，太太52歲，兒子11歲；其主要目標是為年幼兒子預留資產及保障。由於客戶年齡較高，代理人建議以太太為受保人、兒子為受益人，但客戶起初把受保人與受益人的角色混淆，因而抗拒以太太名義安排。代理人改用不同方式解釋保單角色及分配安排後，客戶表示理解，但尚未確定來港時間，因此仍未簽單。",
        "advice": "客戶未必熟悉受保人、保單持有人及受益人的分別。當客戶第一次沒有接受方案時，不應直接判斷為沒有需要；可改用更簡單的關係圖或情境，再次說明資產最終由誰取得及何時可使用。錄音提及的分配安排仍須以正式保單條款及公司確認為準。",
        "stages": {
            "duringNeed": "客戶屬第二段婚姻，本人七十多歲，太太52歲，兒子11歲。他最關心的是為兒子預留資產；在討論兒子的理財安排後，代理人提出以人壽保障增加可留給兒子的資金。由於客戶年齡較高，方案考慮以太太為受保人、兒子為受益人。",
            "duringObjection": "客戶聽到以太太為受保人時立即抗拒，擔心資產會留給太太。代理人重新解釋太太是受保人而兒子是受益人，並按錄音說明保單可預先設定日後分配安排；客戶理解若較早發生身故可提供保障，若受保人長壽，兒子仍可按安排使用保單價值。",
            "signResult": "客戶尚未確定來港時間，本案仍在跟進，未完成簽單。",
        },
    },
    "case_1795055836485_q70rc": {
        "caseSummary": "客戶原有的銀行儲蓄計劃到期，因本身已有持續儲蓄習慣，願意再安排一份計劃。代理人透過財務需要分析，了解客戶日後在內地退休的打算，並按現有保單安排不同階段的資金使用次序。客戶亦曾擔心代理人退休後的服務銜接；在說明公司服務渠道及後續支援後，最終完成投保。",
        "advice": "每次會面都應留意客戶現有儲蓄計劃的進度和到期時間，並把資料記錄下來。即使原有計劃並非由自己跟進，也可在臨近到期時主動安排檢視；討論時應同時交代資金使用次序、累積時間及日後服務安排。",
        "stages": {
            "before": "客戶在一次談話中提到，其銀行儲蓄計劃已經完成。代理人隨即建議客戶繼續安排一份新的儲蓄計劃，為退休生活作進一步準備。",
            "duringNeed": "代理人透過財務需要分析了解客戶未來計劃在內地退休，並盤點其現有儲蓄保單，再按不同人生階段安排各份保單的使用次序。本次計劃被安排在較後階段使用，以預留較長的累積時間。客戶理解方案後，雙方約定下次會面辦理投保。",
            "duringObjection": "客戶過往習慣在銀行購買儲蓄產品，並擔心代理人日後退休或離職後，無人協助處理提款。代理人說明公司客戶服務渠道及後續服務安排，並強調即使自己退休，仍會盡力維持長期聯繫和協助。",
            "after": "簽單後，銀行職員曾致電客戶推介另一項儲蓄計劃，並詢問為何本保單實際繳付的保費較低。代理人向客戶解釋，本次投保使用了現金券抵扣部分保費，因此實際繳款少於保單所列保費；這項優惠並非銀行方案所提供。",
        },
    },
    "case_1795054011842_98l8d": {
        "caseSummary": "客戶與代理人相識多年，家庭過往亦曾獲得理賠，因此已建立一定信任。退休後，客戶主動查詢退休產品，主要顧慮是非保證分紅的實現率。代理人透過梳理退休需要及提供實際數據回應疑問，客戶最終把原定每年5,000美元的供款提高至10,000美元。",
        "advice": "客戶猶豫時，先確認她真正擔心的問題，再以可核實的數據或過往資料逐項回應。代理人應保持清晰、穩定的專業立場，但仍要讓客戶按自己的需要和承擔能力作出決定。",
        "stages": {
            "before": "客戶是代理人入行初期服務的家庭，一家四口曾投保危疾、醫療及意外保障。投保一年後，丈夫因癌症離世，公司完成相關賠償。雙方多年保持聯繫並建立信任；現時太太約50歲並已退休，希望為往後的退休生活作準備。",
            "duringNeed": "客戶主動聯絡代理人查詢退休產品，亦提到鄰居已購買同公司的相關計劃。會談重點是了解她的退休現金流需要及可接受的供款安排。",
            "duringObjection": "客戶主要擔心非保證分紅的實現率。代理人以實際數據及案例說明，協助她理解相關風險和預期。",
            "duringSigning": "客戶原計劃每年供款5,000美元，經深入溝通後提高至10,000美元。簽單期間客戶仍有猶豫，代理人以清晰分析和穩定立場協助她作出決定。",
            "after": "簽單後已通知客戶確認保單回執。",
            "signResult": "成功簽單。關鍵在於按客戶的退休需要梳理問題，並以實際數據回應她對計劃表現的憂慮。",
        },
    },
    "case_1794893164653_npiln": {
        "caseSummary": "客戶是一對育有初中兒子的年輕夫婦，已在內地投保危疾保障，但認為保額不足。會談先釐清他們對醫療費用、患病後收入中斷及家庭開支的擔憂，再比較危疾與人壽保障的優先次序。由於客戶另有資產可留給兒子，雙方同意現階段先補足危疾保障。",
        "advice": "先盤點客戶已有的社保、醫療及危疾保障，再了解家庭責任和患病後最擔心的財務影響。當客戶同時考慮多種保障時，應清楚說明各自解決的問題，協助客戶按需要安排先後次序。",
        "stages": {
            "before": "個案由內地朋友介紹。客戶是一對年輕夫婦，育有一名就讀初中的兒子。他們已在內地投保危疾保障，但認為保額不足，希望進一步增加保障。",
            "duringNeed": "先了解客戶為何認為現有危疾保障不足，並確認除內地社保外是否另有醫療保障；再釐清其主要憂慮是醫療費用、患病後收入中斷，還是家庭生活開支。",
            "duringObjection": "客戶主要關注受保疾病範圍、危疾定義、理賠流程及多次賠償條款。透過詳細講解計劃內容、展示保單中的危疾定義並說明索償程序，逐一回應疑問。",
            "duringSigning": "雙方比較了增加危疾保障與人壽保障的優先次序。經分析，危疾保障可應付患病後的醫療費用、休養期間的生活開支及樓按等即時債務；由於客戶另有資產可留給兒子，人壽保障可於日後再作補充。",
            "signResult": "成功簽單。方案回應了客戶對醫療支出及家庭生活開支的憂慮，也讓客戶明白及早投保有助控制保費。",
        },
    },
    "case_1794882326743_c8a8r": {
        "caseSummary": "客戶與代理人相識多年，家庭過往亦曾獲得理賠，因此已建立一定信任。退休後，客戶主動查詢退休產品，主要顧慮是非保證分紅的實現率。代理人透過梳理退休需要及提供實際數據回應疑問，客戶最終把原定每年5,000美元的供款提高至10,000美元。",
        "advice": "客戶猶豫時，先確認她真正擔心的問題，再以可核實的數據或過往資料逐項回應。代理人應保持清晰、穩定的專業立場，但仍要讓客戶按自己的需要和承擔能力作出決定。",
        "stages": {
            "before": "客戶是代理人入行初期服務的家庭，一家四口曾投保危疾、醫療及意外保障。投保一年後，丈夫因癌症離世，公司完成相關賠償。雙方多年保持聯繫並建立信任；現時太太約50歲並已退休，希望為往後的退休生活作準備。",
            "duringNeed": "客戶主動聯絡代理人查詢退休產品，亦提到鄰居已購買同公司的相關計劃。會談重點是了解她的退休現金流需要及可接受的供款安排。",
            "duringObjection": "客戶主要擔心非保證分紅的實現率。代理人以實際數據及案例說明，協助她理解相關風險和預期。",
            "duringSigning": "客戶原計劃每年供款5,000美元，經深入溝通後提高至10,000美元。簽單期間客戶仍有猶豫，代理人以清晰分析和穩定立場協助她作出決定。",
            "after": "簽單後已通知客戶確認保單回執。",
            "signResult": "成功簽單。關鍵在於按客戶的退休需要梳理問題，並以實際數據回應她對計劃表現的憂慮。",
        },
    },
    "case_1794820641054_ut83n": {
        "caseSummary": "客戶原有保障只有公司團體醫療，投保時主要比較保費、墊底費及不同公司的服務。代理人在一個月內與客戶會面約三至四次，逐步解釋年齡增加對保費的影響、不同墊底費的差異，以及儲蓄安排如何預留日後醫療保費。健康申報後出現不保事項，代理人再協助安排檢查及申請覆核，最終透過持續跟進建立信任並完成投保。",
        "advice": "先聆聽並確認客戶的真正需要，再針對保費、墊底費、保障範圍及服務等疑問逐項解答。客戶比較不同公司時，不應只介紹產品；多次會面、健康申報後的跟進，以及對不保事項的處理，同樣是建立信任的重要部分。",
        "stages": {
            "duringNeed": "客戶主要關注現有保障是否足以應付日後的醫療需要，因此先了解其公司團體醫療的保障缺口、預算及長期保費承擔能力。",
            "duringObjection": "客戶起初較關注保費及墊底費水平，也擔心年齡增加後保費上升。代理人比較不同墊底費對保障及保費的影響，協助客戶選擇較適合的方案；同時配合儲蓄安排，為日後醫療保費預留資金。",
            "duringSigning": "一個月內共會面約三至四次。客戶需要時間考慮，也比較了不同保險公司，並透過多次接觸了解代理人的服務。完成健康申報後出現不保事項，代理人進一步解釋處理方法，逐步建立客戶信心。",
            "after": "簽單後，代理人協助客戶在香港完成相關檢查，並就不保事項申請覆核。持續跟進讓客戶感受到服務價值，也加深了雙方信任。",
        },
    },
    "case_1794456762238_6qxgp": {
        "caseSummary": "個案由親戚介紹，客戶已主動表示希望投保危疾保障，亦沒有提出明顯異議。代理人按其需要準備計劃書，計算保費並說明計劃內容；在確認客戶理解保障安排後完成投保。原始錄音未提供更多簽單後跟進資料。",
        "advice": "當客戶已有清晰需要時，仍應先核對其現有保障及實際缺口，再以計劃書說明保障內容、主要條款和保費。錄音沒有提及的處理步驟不作補充，實務上仍須按正式流程完成需要分析及文件核對。",
        "stages": {
            "before": "個案由親戚介紹，客戶是親戚的朋友。",
            "duringNeed": "客戶已主動表示希望投保危疾保障。代理人按其需要準備計劃書，計算保費並清楚說明保障內容。",
        },
    },
    "case_1794456417798_o14t1": {
        "caseSummary": "個案由朋友介紹。客戶在會面前已了解本公司的計劃，亦正比較其他保險公司的方案；其主要考慮並非不理解產品，而是最終應選擇哪一家公司。由於客戶未能接受本公司的方案，本次個案未有成交。",
        "advice": "遇到已取得多家公司方案的客戶，應先了解其比較標準和最重視的因素，而不是只重複產品內容。若方案未能切合客戶需要，可及早與直屬主管復盤，檢視分析角度、方案差異及後續跟進方法。",
        "stages": {
            "before": "個案由朋友介紹。",
            "duringNeed": "客戶在會面前已了解本公司的計劃，並正比較其他保險公司與本公司的方案差異。",
            "duringObjection": "客戶對計劃內容已有一定了解，主要考慮應選擇哪一家保險公司。",
        },
    },
    "case_1794455994075_332hp": {
        "caseSummary": "客戶是長沙一所大學的教師，由朋友介紹，並已了解其他公司的儲蓄產品。代理人按客戶為子女準備教育資金的需要說明方案，同時回應她對代理人日後離職、保單缺乏持續跟進的擔憂。透過說明產品特點、個人服務經驗及後續支援，並在客戶到港簽單時安排點對點接送，最終完成投保。",
        "advice": "面對已比較其他公司的客戶，先了解其目標及正在比較的重點，再準確說明方案差異。除了產品內容，也要正面回應客戶對代理人持續服務的顧慮，清楚交代公司支援及日後跟進安排。",
        "stages": {
            "before": "客戶是長沙一所大學的教師，由朋友介紹。她已了解其他公司的產品，代理人其後前往長沙會面，說明本公司產品及個人服務的優勢。",
            "duringNeed": "代理人事前透過介紹人了解客戶背景，因此會面時直接聚焦其子女教育資金需要，並按目標說明可行的儲蓄安排。",
            "duringObjection": "客戶擔心代理人日後離職，保單缺乏持續跟進。代理人因此重點說明長期服務及後續支援安排。",
            "duringSigning": "簽單時正值香港社會事件期間。代理人安排點對點接送，並以較低調及妥善的方式陪同客戶完成相關程序。",
        },
    },
}

# 問卷後台偶爾會在數秒內重複建立相同個案。舊記錄共用同一校訂稿，
# 顯示時則只保留時間較新的那一份。
_SIGNING_EDITORIAL_ALIASES = {
    "case_1795502720936_pyggc": "case_1795502828935_r2psn",
    "case_1795159635372_0kcx6": "case_1795159638952_nhwdu",
    "case_1795159053151_e0i7s": "case_1795159055063_zd0uh",
}

_CLAIM_EDITORIAL_OVERRIDES = {
    "cmwd22p1jvm9jma": {
        "story": "2025年7月，客戶因胸口不適到港怡醫院求醫。檢查後，醫生建議進行血管造影及冠狀動脈介入治療手術。",
        "issue": "首次審核沒有提出額外問題。",
        "resolution": "無須補交文件或作進一步處理。",
        "shortfall": "沒有賠償差額。",
        "note": "保單原有保額為200,000美元。由於病況符合保單的早期危疾定義，公司按保額20%賠償40,000美元；賠償後保單剩餘保額為160,000美元。",
    },
    "cmwd1a212iiyup7": {
        "story": "客戶因頭暈及肌肉無力到養和醫院接受檢查，住院兩天。",
        "issue": "公司首次只賠償兩次磁力共振檢查費用，共26,186港元。初步審核認為相關檢查可於日間中心完成，因此住院期間其餘費用不符合醫療所需。",
        "resolution": "客戶補交醫生信，說明受保人患有幽閉恐懼症，檢查須在全身麻醉下進行。病人雖可自主呼吸，無須使用呼吸機，但檢查期間完全失去知覺，屬監察麻醉，因此有住院需要。公司覆核後接納說明，並按醫療計劃的保障範圍作出賠償。",
        "shortfall": "客戶於2025年11月27至28日住院。索償時提交兩張入院前門診收據，金額分別為1,400港元及2,000港元。由於計劃只保障一次入院前門診，公司只賠償較接近入院日期、金額為2,000港元的門診費用。",
    },
}

# 不允许通过静态服务下载的文件类型 / 以 "." 开头的路径（.git、.env 等）
BLOCKED_SUFFIXES = {".py", ".pyc", ".bat", ".command"}

_TRAD_TO_SIMP = str.maketrans({
    "終": "终", "賠": "赔", "額": "额", "醫": "医", "療": "疗", "墊": "垫",
    "費": "费", "類": "类", "別": "别", "術": "术", "護": "护", "計": "计", "劃": "划",
})

_CASE_SIMP_TO_TRAD = {
    "客户": "客戶", "内地": "內地", "保险": "保險", "理赔": "理賠",
    "资料": "資料", "签单": "簽單", "保费": "保費", "储蓄": "儲蓄",
    "医疗": "醫療", "危疾": "危疾", "寿险": "壽險", "资产": "資產",
    "规划": "規劃", "账户": "帳戶", "现金": "現金", "现有": "現有",
    "退休": "退休", "医院": "醫院", "费用": "費用", "金额": "金額",
    "说明": "說明", "选择": "選擇", "比较": "比較", "发现": "發現",
    "问题": "問題", "时间": "時間", "过程": "過程", "结果": "結果",
    "建议": "建議", "资料": "資料", "提供": "提供", "内容": "內容",
}


def resolve_library(value):
    """Return the real library folder name, or None if not allowed."""
    if value in LIBRARY_DIRS:
        return LIBRARY_DIRS[value]
    if value in LIBRARY_DIRS.values():
        return value
    return None


def default_cfg(parsed, overrides=None):
    """Map a parsed proposal onto the config the deck/IRR model expects."""
    p = dict(parsed.get("profile") or {})
    fx = p.get("fx")
    if not fx:
        fx = DEFAULT_FX
        print(f"[warn] proposal 未提供汇率，使用默认值 {DEFAULT_FX}，请确认是否合适")
    cfg = {
        "product": p.get("product"),
        "insured": p.get("insured"),
        "gender": p.get("gender"),
        "age": p.get("age"),
        "years": p.get("years"),
        "premium": p.get("premium"),
        "levy": p.get("levy") or 0.0,
        "fx": fx,
        "endAge": 100,
        "irrCap": p.get("irrCap") or irr_model.DEFAULT_IRR_CAP,
        "includeLevy": irr_model.DEFAULT_INCLUDE_LEVY,
        "showYears": [20, 30, 40, 50],
        "detail": parsed.get("detail") or {},
        "withdrawal": parsed.get("withdrawalPlan"),
        "promo": {},
        "insuredTitle": None,
        "target": None,
        "advantage": None,
    }
    cfg.update(overrides or {})
    return cfg


def build_request_context(payload):
    """Shared by /api/ppt-* and /api/verify-irr.

    Returns (proposal, cfg). Raises ValueError with a user-readable message
    when the submitted data is unusable.
    """
    proposal = payload.get("proposal") if isinstance(payload.get("proposal"), dict) else None
    profile = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
    rows = payload.get("rows") if isinstance(payload.get("rows"), list) else []

    if proposal is None:
        # Hand-entered data: rebuild a minimal `detail` from the rows.
        detail = {}
        try:
            base_age = int(float(profile.get("age") or 0))
            for row in rows:
                if not isinstance(row, (list, tuple)) or len(row) < 3:
                    continue
                year = int(float(row[0]))
                guaranteed = float(row[1])
                bonus = float(row[2])
                detail[str(year)] = {
                    "year": year, "age": base_age + year,
                    "guaranteed": guaranteed, "reversionary": bonus, "terminal": 0.0,
                    "total": guaranteed + bonus, "page": None,
                }
        except (TypeError, ValueError) as exc:
            raise ValueError(f"年度数据或年龄格式不正确，请检查是否包含非数字内容：{exc}") from exc
        proposal = {"known": bool(detail), "profile": profile, "detail": detail,
                    "withdrawalPlan": None, "stated": {}, "residual": {}, "warnings": []}

    overrides = payload.get("cfg") if isinstance(payload.get("cfg"), dict) else None
    cfg = default_cfg(proposal, overrides)

    # Trust the browser's own inputs for anything the user typed over.
    for key in ("product", "age", "years", "premium", "levy", "fx"):
        if key in profile and profile[key] not in (None, ""):
            cfg[key] = profile[key]

    if not cfg.get("detail"):
        raise ValueError("Missing yearly surrender values (rows)")
    return proposal, cfg


@lru_cache(maxsize=512)
def _pdf_lines(path_str, mtime_ns):
    """Read one PDF once; cached until the file changes (mtime is part of the key)."""
    from pypdf import PdfReader
    reader = PdfReader(path_str)
    lines = []
    for page in reader.pages:
        text = page.extract_text() or ""
        lines.extend(line.strip() for line in text.splitlines() if line.strip())
    lines = tuple(lines)
    return lines, tuple(_normalize(line) for line in lines)


def _normalize(value):
    value = unicodedata.normalize("NFKC", value).translate(_TRAD_TO_SIMP)
    return re.sub(r"[\s\W_]+", "", value)


def _claim_text(value, limit=6000):
    """Clean questionnaire text without changing its meaning."""
    if value is None:
        return ""
    text = str(value).replace("\x0b", "\n").replace("\r\n", "\n")
    text = re.sub(r"[\t ]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:limit]


def _claim_list(value):
    if isinstance(value, list):
        return [_claim_text(item, 180) for item in value if _claim_text(item, 180)]
    text = _claim_text(value, 180)
    return [text] if text else []


def _written_case_text(value, limit=6000):
    """Make new voice transcriptions easier to read without inventing facts.

    Known cases use the human-edited copy above.  This conservative fallback
    removes common Cantonese fillers and converts only unambiguous wording for
    future questionnaire submissions.
    """
    text = _claim_text(value, limit)
    if not text:
        return ""
    replacements = (
        ("是他们美容院的一个老师", ""),
        ("是他們美容院的一個老師", ""),
        ("（该段录音只有「就这两个都可以」，无有效信息）", ""),
        ("（該段錄音只有「就這兩個都可以」，無有效資訊）", ""),
        ("我哋", "我們"), ("你哋", "你們"), ("佢哋", "他們"),
        ("同埋", "以及"), ("跟住", "其後"), ("畀返", "提供給"),
        ("畀", "給"), ("喺", "在"), ("冇", "沒有"), ("唔", "不"),
        ("嘅", "的"), ("佢", "客戶"), ("咗", "了"), ("嚟", "來"),
        ("係", "是"), ("嗰", "該"), ("呢個", "這個"),
        ("點解", "為甚麼"), ("有冇", "有沒有"), ("啲", "一些"),
        ("agent", "代理人"), ("presentation", "方案說明"),
        ("ok", "即可"), ("OK", "即可"),
        ("cold call", "主動聯絡"), ("one time closing", "一次促成"),
        ("summary", "摘要"),
        ("其实", ""), ("其實", ""), ("就是", "是"),
        ("然后", "其後"), ("然後", "其後"), ("我觉得", "代理人認為"),
        ("我覺得", "代理人認為"), ("录音", "原資料"), ("錄音", "原資料"),
    )
    for source, target in replacements:
        text = text.replace(source, target)
    text = re.sub(r"(?:㗎喇|㗎啦|㗎|咋嘛|咋|啦|囉|喎|呀|吖)(?=\s|$|[，。！？])", "", text)
    text = re.sub(r"(?:^|[，。！？\s])(?:咁|即係|其實呢)(?=[，。！？\s])", " ", text)
    text = re.sub(r"（[^）]*(?:未录制|未錄製)[^）]*）", "", text)
    text = re.sub(r"[^。！？；]*?(?:未录制|未錄製)[^。！？；]*", "", text)
    text = re.sub(r"([，。！？])(?:\s*[，。！？])+", r"\1", text)
    text = re.sub(r"[ \t]+", " ", text).strip(" ，")
    if text in ("未录制", "未錄製", "无有效内容", "無有效內容"):
        return ""
    if _S2T is not None:
        text = _S2T.convert(text)
    for source, target in _CASE_SIMP_TO_TRAD.items():
        text = text.replace(source, target)
    return text[:limit]


def _apply_signing_editorial(item):
    """Return the workbench-facing, written-language version of a case."""
    result = dict(item)
    result["caseSummary"] = _written_case_text(result.get("caseSummary"))
    result["advice"] = _written_case_text(result.get("advice"))
    result["stages"] = {
        key: _written_case_text(value)
        for key, value in (result.get("stages") or {}).items()
    }
    item_id = result.get("id")
    canonical_id = _SIGNING_EDITORIAL_ALIASES.get(item_id, item_id)
    override = _SIGNING_EDITORIAL_OVERRIDES.get(canonical_id, {})
    for key in ("caseSummary", "advice"):
        if override.get(key):
            result[key] = _written_case_text(override[key])
    if override.get("stages"):
        result["stages"].update({
            key: _written_case_text(value)
            for key, value in override["stages"].items()
        })
    return result


def _case_label(value, limit=180):
    """Normalise short questionnaire labels to the workbench's written Chinese."""
    text = _claim_text(value, limit)
    replacements = (
        ("年轻", "年輕"), ("内地", "內地"), ("理财", "理財"),
        ("规划", "規劃"), ("储蓄", "儲蓄"), ("医疗", "醫療"),
        ("净值", "淨值"), ("投资", "投資"), ("相连", "相連"),
        ("寿险", "壽險"),
        ("客户", "客戶"), ("单身", "單身"), ("个月", "個月"),
        ("内", "內"), ("万", "萬"), ("/", "／"),
        ("完全冇保障", "完全沒有保障"),
        ("冇", "沒有"), ("擔心理賠/唔信任", "擔心理賠／缺乏信任"),
        ("保費貴/超出預算", "保費較高／超出預算"),
    )
    for source, target in replacements:
        text = text.replace(source, target)
    return text


def _case_label_list(value):
    return [_case_label(item) for item in _claim_list(value) if _case_label(item)]


def _apply_claim_editorial(item):
    """Apply fact-preserving written copy to a formal claim case."""
    result = dict(item)
    for key in ("story", "issue", "resolution", "shortfall", "note"):
        result[key] = _written_case_text(result.get(key))
    override = _CLAIM_EDITORIAL_OVERRIDES.get(result.get("id"), {})
    result.update(override)
    return result


def _is_test_claim(case):
    """Exclude the explicitly identified test questionnaire submission."""
    marker = {
        _normalize(case.get("name") or "").casefold(),
        _normalize(case.get("plan") or "").casefold(),
    }
    return bool(marker & {"test", "測試", "测试"})


def _public_claim(case):
    """Whitelist fields used by the workbench; omit DOB and storage keys."""
    images = []
    for path in case.get("images") or []:
        path = _claim_text(path, 1000)
        if path.startswith("/api/recordings?"):
            images.append(CLAIMS_SITE_ROOT + path)
    item = {
        "id": _claim_text(case.get("id"), 120),
        "submittedAt": int(case.get("submitted_at") or case.get("created_at") or 0),
        "category": _claim_text(case.get("cat"), 80),
        "contributor": _claim_text(case.get("name"), 120),
        "age": _claim_text(case.get("age"), 20),
        "sex": _claim_text(case.get("sex"), 20),
        "policyDate": _claim_text(case.get("pdate"), 30),
        "plan": _claim_text(case.get("plan"), 220),
        "sumAssured": _claim_text(case.get("sum"), 120),
        "deductible": _claim_text(case.get("ded"), 120),
        "reasons": _claim_list(case.get("reason")),
        "story": _claim_text(case.get("story")),
        "issue": _claim_text(case.get("issue")),
        "resolution": _claim_text(case.get("fix")),
        "bill": _claim_text(case.get("bill"), 160),
        "paid": _claim_text(case.get("paid"), 240),
        "shortfall": _claim_text(case.get("short")),
        "note": _claim_text(case.get("note")),
        "attachmentTypes": _claim_list(case.get("atypes")),
        "images": images,
        "imageCount": len(images),
        "audioCount": int(case.get("audio_count") or 0),
    }
    return _apply_claim_editorial(item)


def load_claim_cases(force=False):
    """Fetch the formal questionnaire, caching briefly for fast local use."""
    if WORKBENCH_DATA_MODE != "remote":
        return _load_local_claim_cases()
    now = time.time()
    with _claims_lock:
        if not force and _claims_cache["cases"] and now - _claims_cache["at"] < 300:
            return list(_claims_cache["cases"])
    request = Request(CLAIMS_CASES_URL, headers={"User-Agent": "AIA-Local-Workbench/1.0"})
    try:
        with urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        return _load_local_claim_cases()
    raw_cases = payload.get("data") if isinstance(payload, dict) else []
    cases = [_public_claim(item) for item in raw_cases or []
             if isinstance(item, dict) and not _is_test_claim(item)]
    cases.sort(key=lambda item: item["submittedAt"], reverse=True)
    with _claims_lock:
        _claims_cache.update({"at": now, "cases": cases})
    return list(cases)


def _load_local_claim_cases():
    """Load the reviewed, sanitized claims cache without any network call."""
    try:
        payload = json.loads(CLAIMS_CASE_CACHE_FILE.read_text(encoding="utf-8"))
        cases = payload.get("cases", []) if isinstance(payload, dict) else []
        cases = [dict(item) for item in cases if isinstance(item, dict)]
        cases.sort(key=lambda item: int(item.get("submittedAt") or 0), reverse=True)
    except (OSError, ValueError, TypeError):
        cases = []
    with _claims_lock:
        _claims_cache.update({"at": time.time(), "cases": cases})
    return list(cases)


def _is_test_signing_case(case):
    """Exclude submissions explicitly labelled as test data."""
    summary = case.get("summary") if isinstance(case.get("summary"), dict) else {}
    markers = {
        _normalize(case.get("agent_name") or "").casefold(),
        _normalize(summary.get("case_summary") or "").casefold(),
    }
    return bool(markers & {"test", "測試", "测试"})


def _public_signing_case(case):
    """Whitelist non-identifying fields used by the signing-case library."""
    tags = case.get("tags") if isinstance(case.get("tags"), dict) else {}
    summary = case.get("summary") if isinstance(case.get("summary"), dict) else {}
    sign_success = _claim_text(
        tags.get("sign_success") or tags.get("sign_success_text"), 80
    )
    sign_success_text = _claim_text(tags.get("sign_success_text"), 240)
    if sign_success_text == sign_success:
        sign_success_text = ""
    transcripts = (
        case.get("editable_transcription")
        if isinstance(case.get("editable_transcription"), dict)
        else case.get("text_segments")
        if isinstance(case.get("text_segments"), dict)
        else {}
    )
    source_detail = (
        tags.get("new_customer_source")
        if tags.get("customer_source_type") == "新客"
        else tags.get("old_customer_scene")
    )
    stages = {
        "before": _claim_text(transcripts.get("before")),
        "duringNeed": _claim_text(
            transcripts.get("during-need") or transcripts.get("during_need")
        ),
        "duringObjection": _claim_text(
            transcripts.get("during-objection") or transcripts.get("during_objection")
        ),
        "duringSigning": _claim_text(
            transcripts.get("during-signing") or transcripts.get("during_signing")
        ),
        "after": _claim_text(transcripts.get("after")),
        "signResult": _claim_text(
            transcripts.get("sign-result") or transcripts.get("sign_result")
        ),
    }
    recordings = case.get("recordings") if isinstance(case.get("recordings"), list) else []
    item = {
        "id": _claim_text(case.get("id"), 120),
        "submittedAt": int(case.get("submitted_at") or case.get("created_at") or 0),
        "contributor": _claim_text(case.get("agent_name"), 120) or "Helen Lui",
        "isProxy": bool(case.get("is_proxy")),
        "inputMode": _claim_text(case.get("input_mode"), 30),
        "customerAge": _case_label(tags.get("customer_age"), 40),
        "customerTypes": _case_label_list(tags.get("customer_type")),
        "sourceType": _case_label(tags.get("customer_source_type"), 40),
        "sourceDetail": _case_label(source_detail, 160),
        "priorCoverage": _case_label(tags.get("prior_coverage"), 160),
        "productTypes": _case_label_list(tags.get("product_types")),
        "annualPremium": _case_label(tags.get("annual_premium"), 80),
        "dealTimeline": _case_label(tags.get("deal_timeline"), 80),
        "hasObjection": _case_label(tags.get("has_objection"), 20),
        "objections": _case_label_list(tags.get("objections")),
        "otherInsuranceTypes": _case_label_list(tags.get("other_insurance_types")),
        "signSuccess": sign_success,
        "signSuccessText": sign_success_text,
        "caseSummary": _claim_text(summary.get("case_summary")),
        "advice": _claim_text(summary.get("advice_for_newcomers")),
        "stages": stages,
        "audioCount": len(recordings),
    }
    return _apply_signing_editorial(item)


def _attach_local_signing_transcripts(cases):
    """Attach local, reviewable audio transcripts without replacing case facts."""
    local_cases = {}
    if SIGNING_CASE_CACHE_FILE.is_file():
        try:
            cached_payload = json.loads(SIGNING_CASE_CACHE_FILE.read_text(encoding="utf-8"))
            local_cases = {
                item.get("id"): item
                for item in cached_payload.get("cases", [])
                if isinstance(item, dict) and item.get("id")
            }
        except (OSError, ValueError, TypeError):
            local_cases = {}
    if not SIGNING_TRANSCRIPTS_FILE.is_file():
        return [dict(local_cases.get(item.get("id"), item)) for item in cases]
    try:
        payload = json.loads(SIGNING_TRANSCRIPTS_FILE.read_text(encoding="utf-8"))
        recordings = payload.get("recordings") if isinstance(payload, dict) else []
    except (OSError, ValueError, TypeError):
        return cases
    grouped = {}
    for recording in recordings or []:
        if not isinstance(recording, dict) or not recording.get("caseId"):
            continue
        grouped.setdefault(recording["caseId"], []).append(recording)
    output = []
    for case in cases:
        result = dict(case)
        reviewed = local_cases.get(case.get("id"))
        if reviewed:
            for key in ("caseSummary", "advice", "stages", "recordings", "audioTranscripts", "transcriptionSource", "pdfReviewNumber"):
                if key in reviewed:
                    result[key] = reviewed[key]
        local = sorted(grouped.get(case.get("id"), []), key=lambda item: int(item.get("recordingNo", 0)))
        if local:
            result["recordings"] = local
        result.setdefault("recordings", [])
        attached = {
            item.get("section"): {
                "text": item.get("text", ""),
                "segments": item.get("segments", []),
                "audioUrl": item.get("audioUrl", ""),
                "language": item.get("language", "zh"),
                "status": item.get("status", ""),
            }
            for item in local
            if item.get("section")
        }
        if attached:
            result["audioTranscripts"] = {**(result.get("audioTranscripts") or {}), **attached}
        output.append(result)
    return output


def _signing_case_signature(case):
    """Identify exact questionnaire resubmissions while ignoring id and time."""
    payload = {
        "agent": case.get("agent_name"),
        "tags": case.get("tags"),
        "summary": case.get("summary"),
        "transcripts": case.get("editable_transcription") or case.get("text_segments"),
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def load_signing_cases(force=False):
    """Fetch the formal signing questionnaire with a short local cache."""
    if WORKBENCH_DATA_MODE != "remote":
        return _load_local_signing_cases()
    now = time.time()
    with _signing_lock:
        if not force and _signing_cache["cases"] and now - _signing_cache["at"] < 300:
            return list(_signing_cache["cases"])
    request = Request(SIGNING_CASES_URL, headers={"User-Agent": "AIA-Local-Workbench/1.0"})
    try:
        with urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        return _load_local_signing_cases()
    raw_cases = payload.get("data") if isinstance(payload, dict) else []
    eligible = [item for item in raw_cases or []
                if isinstance(item, dict) and not _is_test_signing_case(item)]
    eligible.sort(
        key=lambda item: int(item.get("submitted_at") or item.get("created_at") or 0),
        reverse=True,
    )
    cases = []
    seen = set()
    for item in eligible:
        signature = _signing_case_signature(item)
        if signature in seen:
            continue
        seen.add(signature)
        cases.append(_public_signing_case(item))
    cases.sort(key=lambda item: item["submittedAt"], reverse=True)
    cases = _attach_local_signing_transcripts(cases)
    # Apply the same final written-language pass after local reviewed data is
    # overlaid; otherwise the cache could reintroduce the raw questionnaire
    # wording after the remote case had already been cleaned.
    cases = [_apply_signing_editorial(item) for item in cases]
    with _signing_lock:
        _signing_cache.update({"at": now, "cases": cases})
    return list(cases)


def _load_local_signing_cases():
    """Load the reviewed, sanitized signing-case cache without networking."""
    try:
        payload = json.loads(SIGNING_CASE_CACHE_FILE.read_text(encoding="utf-8"))
        cases = payload.get("cases", []) if isinstance(payload, dict) else []
        cases = [
            _apply_signing_editorial(dict(item))
            for item in cases
            if isinstance(item, dict)
        ]
        cases.sort(key=lambda item: int(item.get("submittedAt") or 0), reverse=True)
    except (OSError, ValueError, TypeError):
        cases = []
    with _signing_lock:
        _signing_cache.update({"at": time.time(), "cases": cases})
    return list(cases)


class AppHandler(SimpleHTTPRequestHandler):
    extensions_map = SimpleHTTPRequestHandler.extensions_map | {
        ".js": "application/javascript",
        ".mjs": "application/javascript",
        ".vtt": "text/vtt; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".webm": "audio/webm",
    }

    def __init__(self, *args, **kwargs):
        # 静态文件始终从项目目录提供，而不是"当前工作目录"
        super().__init__(*args, directory=str(SITE_ROOT), **kwargs)

    # ------------------------------------------------------------------ #
    # 通用响应工具
    # ------------------------------------------------------------------ #
    def end_headers(self):
        # 页面/脚本频繁修改，避免同事看到旧版本；
        # 但 assets（大 PDF 等）允许"校验后复用"，不必每次重新下载。
        path = urlparse(self.path).path
        if path.startswith("/assets/"):
            self.send_header("Cache-Control", "no-cache")
        else:
            self.send_header("Cache-Control", "no-store, max-age=0")
        super().end_headers()

    def send_text_error(self, status, message):
        """Replacement for send_error().

        send_error() puts `message` into the HTTP status line, which must be
        latin-1; Chinese text there raises UnicodeEncodeError and the browser
        only sees a dropped connection. Here the message goes in the body.
        """
        body = str(message).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self, limit):
        try:
            length = int(self.headers.get("Content-Length", 0) or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > limit:
            self.send_text_error(400, "Invalid request size")
            return None
        return self.rfile.read(length)

    def _read_json(self, limit):
        raw = self._read_body(limit)
        if raw is None:
            return None
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self.send_text_error(400, "Invalid JSON")
            return None
        if not isinstance(payload, dict):
            self.send_text_error(400, "Expected a JSON object")
            return None
        return payload

    # ------------------------------------------------------------------ #
    # 静态文件保护 + 路由
    # ------------------------------------------------------------------ #
    def _is_blocked_path(self):
        parts = [p for p in unquote(urlparse(self.path).path).split("/") if p]
        if any(p.startswith(".") for p in parts):  # .git / .env / .github ...
            return True
        return bool(parts) and Path(parts[-1]).suffix.lower() in BLOCKED_SUFFIXES

    def do_HEAD(self):
        if self._is_blocked_path():
            self.send_text_error(404, "Not found")
            return
        if urlparse(self.path).path.lower().endswith(".mp4"):
            self.send_video(head_only=True)
            return
        super().do_HEAD()

    def do_GET(self):
        request = urlparse(self.path)
        if request.path == "/api/health":
            self.send_json({
                "ok": True,
                "service": "aia-ai-workbench",
                "mode": f"internal-no-login-{WORKBENCH_DATA_MODE}-data",
                "timestamp": int(time.time() * 1000),
            })
            return
        if request.path == "/api/library-files":
            self.send_library_files(parse_qs(request.query))
            return
        if request.path == "/api/product-content":
            self.send_product_content(parse_qs(request.query))
            return
        if request.path == "/api/claim-cases":
            self.send_claim_cases(parse_qs(request.query))
            return
        if request.path == "/api/signing-cases":
            self.send_signing_cases(parse_qs(request.query))
            return
        if self._is_blocked_path():
            self.send_text_error(404, "Not found")
            return
        if request.path.lower().endswith(".mp4"):
            self.send_video()
            return
        super().do_GET()

    def send_claim_cases(self, query):
        """Return formal questionnaire cases only; never return the test entry."""
        try:
            force = (query.get("refresh") or [""])[0] == "1"
            cases = load_claim_cases(force=force)
            self.send_json({
                "cases": cases,
                "count": len(cases),
                "source": "local-cache" if WORKBENCH_DATA_MODE != "remote" else CLAIMS_SITE_ROOT,
                "updatedAt": int(time.time() * 1000),
            })
        except Exception as exc:
            # Keep the workbench usable if the remote questionnaire is offline.
            cached = list(_claims_cache.get("cases") or [])
            self.send_json({
                "cases": cached,
                "count": len(cached),
                "source": CLAIMS_SITE_ROOT,
                "error": f"暫時未能更新正式問卷資料：{exc}",
            })

    def send_signing_cases(self, query):
        """Return sanitized records from the formal signing-case questionnaire."""
        try:
            force = (query.get("refresh") or [""])[0] == "1"
            cases = load_signing_cases(force=force)
            self.send_json({
                "cases": cases,
                "count": len(cases),
                "source": "local-cache" if WORKBENCH_DATA_MODE != "remote" else SIGNING_SITE_ROOT,
                "updatedAt": int(time.time() * 1000),
            })
        except Exception as exc:
            cached = list(_signing_cache.get("cases") or [])
            self.send_json({
                "cases": cached,
                "count": len(cached),
                "source": SIGNING_SITE_ROOT,
                "error": f"暫時未能更新簽單案例問卷：{exc}",
            })

    def send_video(self, head_only=False):
        """Serve MP4 files with byte-range support so browser seeking works."""
        path = Path(self.translate_path(urlparse(self.path).path))
        if not path.is_file():
            self.send_text_error(404, "Not found")
            return
        size = path.stat().st_size
        start, end = 0, max(0, size - 1)
        range_header = self.headers.get("Range", "")
        partial = False
        if range_header.startswith("bytes="):
            match = re.fullmatch(r"(\d*)-(\d*)", range_header[6:].strip())
            if not match:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            first, last = match.groups()
            if first:
                start = int(first)
                end = int(last) if last else end
            elif last:
                length = min(int(last), size)
                start = size - length
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            end = min(end, size - 1)
            partial = True

        length = max(0, end - start + 1)
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if head_only:
            return
        try:
            with path.open("rb") as source:
                source.seek(start)
                remaining = length
                while remaining:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        request = urlparse(self.path)
        if request.path == "/api/ppt-from-template":
            self.send_template_ppt()
            return
        if request.path == "/api/ppt-bilingual":
            self.send_template_ppt(bilingual=True)
            return
        if request.path == "/api/parse-proposal":
            self.send_parsed_proposal()
            return
        if request.path == "/api/verify-irr":
            self.send_irr_verification()
            return
        self.send_text_error(404, "Not found")

    def _template_path(self):
        template_path = (SITE_ROOT / "assets/ppt-reference/gf-template.pptx").resolve()
        try:
            template_path.relative_to(SITE_ROOT)
        except ValueError:
            return None
        return template_path if template_path.is_file() else None

    # ------------------------------------------------------------------ #
    # API
    # ------------------------------------------------------------------ #
    def send_template_ppt(self, bilingual=False):
        """Fill the user's GF template (server-side, python-pptx) and return a
        complete editable 11-page client presentation.

        Accepts either the raw parse result (`proposal`) from
        /api/parse-proposal or a hand-built `{profile, rows}` payload; the
        eleven pages are only filled where the proposal actually carries the
        number, everything else keeps the template's placeholder.
        """
        payload = self._read_json(4_000_000)
        if payload is None:
            return

        try:
            proposal, cfg = build_request_context(payload)
        except ValueError as exc:
            self.send_text_error(400, exc)
            return

        template_path = self._template_path()
        if template_path is None:
            self.send_text_error(404, "GF template not found at assets/ppt-reference/gf-template.pptx")
            return

        try:
            import pptx  # noqa: F401
            import deck_builder
        except ImportError as exc:
            self.send_text_error(500, f"Missing dependency: {exc}. Run: pip install python-pptx")
            return

        try:
            plan = irr_model.build_plan(cfg)
            checks = irr_model.verify(cfg, proposal, plan)
            failed = [check for check in checks if check.get("status") == "fail"]
            if failed:
                reason = "；".join(f"{check.get('name')}：{check.get('detail', '')}" for check in failed)
                self.send_text_error(422, f"IRR 校验未通过，未生成 PPT。{reason}")
                return
            data = deck_builder.build_overview_deck(
                cfg, plan, template_path,
                # Full client output retains every template page.  A legacy
                # caller may explicitly opt out, but an omitted field must
                # never silently discard pages 3--6.
                keep_scenario_pages=payload.get("keepScenarioPages") is not False,
            )
            safe_name = re.sub(r'[\\/:*?"<>|]', '_', str(cfg.get("product") or "overview"))[:60]
            if bilingual:
                simplified = deck_builder.convert_deck_script(data, "t2s")
                traditional = deck_builder.convert_deck_script(data, "s2t")
                archive = io.BytesIO()
                with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
                    bundle.writestr(f"{safe_name}_概览_简体.pptx", simplified)
                    bundle.writestr(f"{safe_name}_概览_繁体.pptx", traditional)
                data = archive.getvalue()
        except Exception as exc:  # surface the real cause to the browser
            self.send_text_error(500, f"Template build failed: {exc}")
            return

        disp_name = f"{safe_name}_概览_简繁体双版本.zip" if bilingual else f"{safe_name}_概览.pptx"

        # HTTP headers are latin-1; provide an ASCII fallback plus a UTF-8
        # filename* (RFC 5987) so browsers get the proper Chinese name.
        content_type = ("application/zip" if bilingual else
                        "application/vnd.openxmlformats-officedocument.presentationml.presentation")
        fallback = "policy_overview_bilingual.zip" if bilingual else "policy_overview.pptx"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Disposition",
                         f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quote(disp_name)}')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_irr_verification(self):
        """Independently re-derive every headline number and report
        PASS / WARN / FAIL per check, with the proposal page each figure came
        from. It never reuses the number it is checking."""
        payload = self._read_json(4_000_000)
        if payload is None:
            return

        try:
            proposal, cfg = build_request_context(payload)
        except ValueError as exc:
            self.send_text_error(400, exc)
            return

        try:
            plan = irr_model.build_plan(cfg)
            checks = irr_model.verify(cfg, proposal, plan)
        except Exception as exc:
            self.send_text_error(500, f"IRR verification failed: {exc}")
            return

        self.send_json({
            "checks": checks,
            "summary": {
                "pass": sum(1 for c in checks if c["status"] == "pass"),
                "warn": sum(1 for c in checks if c["status"] == "warn"),
                "fail": sum(1 for c in checks if c["status"] == "fail"),
            },
            "table": [{
                "year": r["year"], "age": r["age"], "usd": r["usd"], "rmb": r["rmb"],
                "rate": r["rate"], "guaranteed": r["guaranteed"], "page": r.get("page"),
            } for r in plan["table"]],
            "withdrawal": ({
                "startAge": plan["withdrawal"]["startAge"], "endAge": plan["withdrawal"]["endAge"],
                "annual": plan["withdrawal"]["annual"], "count": plan["withdrawal"]["count"],
                "totalWithdrawn": plan["withdrawal"]["totalWithdrawn"],
                "residual": plan["withdrawal"]["residual"],
                "grandTotal": plan["withdrawal"]["grandTotal"],
                "multiple": plan["withdrawal"]["multiple"], "rate": plan["withdrawal"]["rate"],
            } if plan.get("withdrawal") else None),
            "promo": plan["promo"],
            "payments": plan["payments"],
            "sourcePages": proposal.get("sourcePages") or {},
            "warnings": proposal.get("warnings") or [],
        })

    def send_parsed_proposal(self):
        """Auto-parse an AIA proposal PDF server-side (pdfplumber).

        Returns {known, profile, rows, detail, stated, withdrawalPlan,
        residual, sourcePages, rowCount, warnings}.
        """
        raw = self._read_body(10_000_000)
        if raw is None:
            return
        try:
            import pdfplumber  # noqa: F401
        except ImportError:
            self.send_text_error(500, "pdfplumber not installed. Run: pip install pdfplumber")
            return
        try:
            result = parse_proposal(raw)
        except Exception as exc:  # surface the real cause to the browser
            self.send_text_error(500, f"PDF parse failed: {exc}")
            return
        self.send_json(result)

    def send_library_files(self, query):
        library = query.get("library", [""])[0]
        folder = query.get("folder", [""])[0]
        library_dir = LIBRARY_DIRS.get(library)
        if not library_dir or not folder:
            self.send_text_error(400, "Invalid library request")
            return

        base_path = (SITE_ROOT / "assets" / "library" / library_dir).resolve()
        target = (base_path / folder).resolve()
        try:
            target.relative_to(base_path)
        except ValueError:
            self.send_text_error(400, "Invalid folder")
            return
        if not target.is_dir():
            self.send_text_error(404, "Product folder not found")
            return

        files = [
            {"name": item.name, "path": item.relative_to(SITE_ROOT).as_posix()}
            for item in sorted(target.iterdir(), key=lambda item: item.name.casefold())
            if item.is_file() and item.suffix.lower() == ".pdf"
        ]
        self.send_json({"files": files})

    def send_product_content(self, query):
        library = query.get("library", [""])[0]
        folder = query.get("folder", [""])[0]
        try:
            fields = json.loads(query.get("fields", ["[]"])[0])
        except json.JSONDecodeError:
            self.send_text_error(400, "Invalid field request")
            return
        if not isinstance(fields, list) or len(fields) > 32:
            self.send_text_error(400, "Invalid field request")
            return

        # 修复路径穿越：library 必须在白名单内
        library_dir = resolve_library(library)
        if not library_dir or not folder:
            self.send_text_error(400, "Invalid product request")
            return
        library_root = (SITE_ROOT / "assets" / "library" / library_dir).resolve()
        target = (library_root / folder).resolve()
        try:
            target.relative_to(library_root)
        except ValueError:
            self.send_text_error(400, "Invalid product request")
            return
        if not library_root.is_dir() or not target.is_dir():
            self.send_text_error(404, "Product folder not found")
            return

        clean_fields = []
        for field in fields:
            if not isinstance(field, dict):
                continue
            key, label, aliases = field.get("key"), field.get("label"), field.get("aliases", [])
            if not isinstance(key, str) or not isinstance(label, str):
                continue
            if not isinstance(aliases, list):
                aliases = []
            clean_keywords = [w for w in aliases[:16] if isinstance(w, str) and 0 < len(w) <= 30]
            if clean_keywords:
                clean_fields.append({"key": key[:60], "label": label[:80], "keywords": clean_keywords})

        try:
            import pypdf  # noqa: F401
        except ImportError:
            self.send_text_error(500, "PDF reader unavailable. Run: pip install pypdf")
            return

        extracted = {field["key"]: [] for field in clean_fields}
        source_files = []
        for item in sorted(target.iterdir(), key=lambda entry: entry.name.casefold()):
            if not item.is_file() or item.suffix.lower() != ".pdf":
                continue
            try:
                lines, norm_lines = _pdf_lines(str(item), item.stat().st_mtime_ns)
            except Exception:
                continue
            source_files.append(item.name)

            for field in clean_fields:
                keywords = [_normalize(word) for word in field["keywords"]]
                for index, norm_line in enumerate(norm_lines):
                    if any(word in norm_line for word in keywords):
                        evidence = " ".join(lines[max(0, index - 1):min(len(lines), index + 2)])[:360]
                        value = " ".join(lines[index:min(len(lines), index + 3)])[:220]
                        extracted[field["key"]].append(
                            {"value": value, "evidence": evidence, "source": item.name, "found": True})
                        break

        self.send_json({
            "productName": folder,
            "textRead": bool(source_files),
            "sourceFiles": source_files,
            "fields": {
                field["key"]: {
                    "label": field["label"],
                    "results": extracted[field["key"]] or [
                        {"value": "資料暫未提供", "evidence": "", "source": "", "found": False}],
                }
                for field in clean_fields
            },
        })


def auto_pull():
    """启动时从 GitHub 拉取最新代码。仅在设置 AUTO_PULL=1 时启用。"""
    try:
        result = subprocess.run(
            ["git", "pull", "--ff-only", "origin", "main"],
            capture_output=True, text=True, timeout=15, cwd=str(SITE_ROOT),
        )
        if result.returncode == 0:
            print(f"[auto-pull] 已检查更新: {result.stdout.strip() or '已是最新'}")
        else:
            print(f"[auto-pull] 拉取跳过: {result.stderr.strip()[:80]}")
    except Exception as e:
        print(f"[auto-pull] 跳过（{e}）")


def start_periodic_pull(interval=60):
    """后台线程每 interval 秒拉取一次最新代码。"""
    def loop():
        while True:
            time.sleep(interval)
            auto_pull()

    threading.Thread(target=loop, daemon=True).start()


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "4175"))
    # 注意：开启后，任何能推送到 main 的人都能改动本机运行的页面代码。
    # 仅在仓库为私有、且你信任所有协作者时使用。
    if os.environ.get("AUTO_PULL") == "1":
        auto_pull()
        start_periodic_pull(int(os.environ.get("AUTO_PULL_INTERVAL", "60")))
    server = ThreadingHTTPServer((host, port), AppHandler)
    display_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    print(f"AI 工作台 MVP 已启动：http://{display_host}:{port}")
    if host in {"0.0.0.0", "::"}:
        print("内部试用免登录模式：请仅通过公司内网或 VPN 访问，不要将端口暴露到公网。")
    server.serve_forever()
