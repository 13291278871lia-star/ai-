#!/bin/zsh
cd "${0:A:h}" || exit 1
port="${PORT:-4175}"
url="http://127.0.0.1:${port}"
mkdir -p logs

if ! /usr/bin/curl --fail --silent --max-time 2 "$url" >/dev/null; then
  python_cmd="$(command -v python3)"
  if [[ -z "$python_cmd" ]]; then
    print "找不到 Python 3，請先安裝 Python 3。"
    read -r "reply?按 Enter 關閉"
    exit 1
  fi
  HOST=0.0.0.0 PORT="$port" /usr/bin/nohup "$python_cmd" -u serve.py >>logs/server.log 2>&1 </dev/null &
fi

for attempt in {1..25}; do
  if /usr/bin/curl --fail --silent --max-time 1 "$url" >/dev/null; then
    lan_ip="$(/usr/sbin/ipconfig getifaddr en0 2>/dev/null)"
    if [[ -z "$lan_ip" ]]; then
      lan_ip="$(/usr/sbin/ipconfig getifaddr en1 2>/dev/null)"
    fi
    print "AI 工作台已启动（内部试用免登录模式）。"
    print "本机访问：$url"
    if [[ -n "$lan_ip" ]]; then
      print "同事请使用：http://${lan_ip}:${port}/"
    else
      print "请将本机内网 IP 替换到：http://<本机内网IP>:${port}/"
    fi
    open "$url"
    exit 0
  fi
  sleep 0.2
done
print "工作台未能启动，请查看 logs/server.log。"
read -r "reply?按 Enter 关闭"
