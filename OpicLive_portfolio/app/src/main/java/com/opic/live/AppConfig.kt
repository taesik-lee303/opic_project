package com.opic.live

object AppConfig {
    enum class Target {
        Emulator,
        PhoneOnSameWifi,
        Production,
    }

    private const val LOCAL_PORT = 8000

    // Change this to your PC/server LAN IP when testing on a real phone.
    private const val PHONE_TEST_HOST = "34.28.9.43"

    // Change this after the backend is deployed behind HTTPS/WSS.
    private const val PRODUCTION_HOST = "opic.example.com"

    private val target = Target.PhoneOnSameWifi

    val baseHttpUrl: String
        get() = when (target) {
            Target.Emulator -> "http://10.0.2.2:$LOCAL_PORT"
            Target.PhoneOnSameWifi -> "http://$PHONE_TEST_HOST:$LOCAL_PORT"
            Target.Production -> "https://$PRODUCTION_HOST"
        }

    val baseWsUrl: String
        get() = when (target) {
            Target.Emulator -> "ws://10.0.2.2:$LOCAL_PORT"
            Target.PhoneOnSameWifi -> "ws://$PHONE_TEST_HOST:$LOCAL_PORT"
            Target.Production -> "wss://$PRODUCTION_HOST"
        }
}
