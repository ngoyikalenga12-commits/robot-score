[app]
title = Robot Score
package.name = robotscore
package.domain = org.monrobot
source.dir = .
source.include_exts = py
version = 1.0
requirements = python3,openssl,certifi
orientation = portrait
fullscreen = 0
android.permissions = INTERNET
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
android.build_tools_version = 35.0.0
p4a.bootstrap = webview
p4a.port = 8000

[buildozer]
log_level = 2
