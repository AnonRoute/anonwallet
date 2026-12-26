package org.anonwallet.android.core

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.math.BigDecimal
import java.net.InetSocketAddress
import java.net.Proxy
import java.util.concurrent.TimeUnit

class SwapException(message: String) : Exception(message)

data class SwapEndpoint(val viaTor: Boolean, val viaOnion: Boolean)

/** Minimal client for the AnonRoute swap API (anonroute.to). */
object SwapClient {
    const val CLEARNET = "https://anonroute.to"
    const val ONION = "http://anonrotpadwfyk6pgvratzlcl6e24imzuodgotip74hn6krj3xtx54id.onion"

    private val JSON = "application/json".toMediaType()
    private val TERMINAL = setOf("FINISHED", "FAILED", "REFUNDED", "EXPIRED", "HALTED")

    fun isTerminal(status: String): Boolean = status.uppercase() in TERMINAL

    fun statusLabel(status: String): String = when (status.uppercase()) {
        "WAITING" -> "Waiting for deposit"
        "CONFIRMING" -> "Confirming deposit"
        "EXCHANGING" -> "Exchanging"
        "SENDING" -> "Sending payout"
        "FINISHED" -> "Finished"
        "FAILED" -> "Failed"
        "REFUNDED" -> "Refunded"
        "EXPIRED" -> "Expired"
        "HALTED" -> "Halted — contact support"
        "PARTIAL" -> "Partial deposit"
        else -> status.replace('_', ' ').lowercase().replaceFirstChar { it.uppercase() }
    }

    fun statusHint(status: String): String = when (status.uppercase()) {
        "WAITING" -> "Send exactly the amount shown to the deposit address (the network fee is added on top). This screen updates automatically."
        "CONFIRMING" -> "Deposit detected; waiting for network confirmations."
        "EXCHANGING" -> "The provider is exchanging your funds."
        "SENDING" -> "The payout is being sent to your destination address."
        "FINISHED" -> "Swap complete. The payout was sent to your destination address."
        "FAILED" -> "The swap failed. Contact AnonRoute support and have the order ID ready."
        "REFUNDED" -> "The deposit was refunded to your refund address."
        "EXPIRED" -> "The order expired before a deposit arrived."
        "HALTED" -> "The order is on hold. Contact AnonRoute support with the order ID."
        "PARTIAL" -> "A partial deposit was received. Contact AnonRoute support with the order ID."
        else -> ""
    }

    fun endpointText(endpoint: SwapEndpoint?): String = when {
        endpoint == null -> "AnonRoute"
        endpoint.viaOnion -> "AnonRoute via Tor (onion mirror)"
        endpoint.viaTor -> "AnonRoute via Tor"
        else -> "AnonRoute direct (Tor off)"
    }

    fun formatAmount(value: Any?): String {
        if (value == null || value == JSONObject.NULL) return "—"
        return try {
            val text = value.toString().trim()
            if (text.isEmpty()) return "—"
            BigDecimal(text).stripTrailingZeros().toPlainString()
        } catch (_: Exception) {
            value.toString()
        }
    }

    private fun buildClient(useTor: Boolean, timeoutSeconds: Long): OkHttpClient {
        val builder = OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(timeoutSeconds, TimeUnit.SECONDS)
            .writeTimeout(15, TimeUnit.SECONDS)
            .callTimeout(timeoutSeconds + 5, TimeUnit.SECONDS)
        if (useTor) {
            builder.proxy(Proxy(Proxy.Type.SOCKS, InetSocketAddress("127.0.0.1", 9050)))
        }
        return builder.build()
    }

    private suspend fun request(
        method: String,
        path: String,
        payload: JSONObject? = null,
        useTor: Boolean,
        timeoutSeconds: Long = 30,
    ): Pair<JSONObject, SwapEndpoint> = withContext(Dispatchers.IO) {
        val bases = if (useTor) {
            listOf(ONION to true, CLEARNET to false)
        } else {
            listOf(CLEARNET to false)
        }
        var lastError: Throwable? = null
        for ((base, onion) in bases) {
            val client = buildClient(useTor, timeoutSeconds)
            try {
                val builder = Request.Builder()
                    .url(base + path)
                    .header("Accept", "application/json")
                if (method == "GET") {
                    builder.get()
                } else {
                    builder.post((payload ?: JSONObject()).toString().toRequestBody(JSON))
                }
                client.newCall(builder.build()).execute().use { response ->
                    val text = response.body?.string().orEmpty()
                    if (!response.isSuccessful) throw IOException("HTTP ${response.code}")
                    val parsed = JSONObject(text)
                    if (parsed.has("error") && !parsed.isNull("error")) {
                        throw SwapException(parsed.optString("error"))
                    }
                    return@withContext Pair(parsed, SwapEndpoint(useTor, onion))
                }
            } catch (e: SwapException) {
                throw e
            } catch (e: Exception) {
                lastError = e
            } finally {
                client.dispatcher.executorService.shutdown()
                client.connectionPool.evictAll()
            }
        }
        if (useTor) {
            throw SwapException("AnonRoute is unreachable through Tor: ${lastError?.message ?: "network error"}")
        }
        throw SwapException("AnonRoute is unreachable: ${lastError?.message ?: "network error"}")
    }

    suspend fun getCoins(useTor: Boolean): Pair<List<JSONObject>, SwapEndpoint> {
        val (data, endpoint) = request("GET", "/api/coins", null, useTor, timeoutSeconds = 25)
        val array = data.optJSONArray("coins")
            ?: throw SwapException("AnonRoute returned an empty currency list.")
        val coins = (0 until array.length()).mapNotNull { array.optJSONObject(it) }
        if (coins.isEmpty()) throw SwapException("AnonRoute returned an empty currency list.")
        return Pair(coins, endpoint)
    }

    suspend fun getQuote(
        useTor: Boolean,
        fromTicker: String,
        fromNetwork: String,
        toTicker: String,
        toNetwork: String,
        amountText: String,
        privacyOnly: Boolean = true,
    ): Pair<List<JSONObject>, SwapEndpoint> {
        val amount = amountText.trim().replace(",", "").toDoubleOrNull()
            ?: throw SwapException("Enter a valid amount.")
        if (!amount.isFinite() || amount <= 0.0) throw SwapException("Enter an amount greater than zero.")
        val payload = JSONObject().apply {
            put("from", fromTicker)
            put("fromNetwork", fromNetwork)
            put("to", toTicker)
            put("toNetwork", toNetwork)
            put("amount", amount)
            if (privacyOnly) put("kyc", "A")
        }
        val (data, endpoint) = request("POST", "/api/quote", payload, useTor, timeoutSeconds = 95)
        val array = data.optJSONArray("routes") ?: JSONArray()
        val routes = (0 until array.length()).mapNotNull { array.optJSONObject(it) }
        return Pair(routes, endpoint)
    }

    suspend fun createOrder(
        useTor: Boolean,
        quoteToken: String,
        address: String,
        refundAddress: String?,
        addressMemo: String?,
    ): Pair<JSONObject, SwapEndpoint> {
        val payload = JSONObject().apply {
            put("quoteToken", quoteToken)
            put("address", address)
            if (!refundAddress.isNullOrBlank()) put("refundAddress", refundAddress)
            if (!addressMemo.isNullOrBlank()) put("addressMemo", addressMemo)
        }
        val (data, endpoint) = request("POST", "/api/order", payload, useTor, timeoutSeconds = 65)
        if (data.optString("id").isBlank()) throw SwapException("AnonRoute did not return an order ID.")
        return Pair(data, endpoint)
    }

    suspend fun getOrder(useTor: Boolean, orderId: String): Pair<JSONObject, SwapEndpoint> {
        val encoded = java.net.URLEncoder.encode(orderId, "UTF-8")
        val (data, endpoint) = request("GET", "/api/order/$encoded", null, useTor, timeoutSeconds = 30)
        val order = data.optJSONObject("order")
            ?: throw SwapException("Unexpected response while reading the order.")
        return Pair(order, endpoint)
    }
}
