package org.anonwallet.android.core

import im.molly.monero.sdk.MoneroNetwork
import im.molly.monero.sdk.PublicAddress
import java.math.BigDecimal
import java.math.RoundingMode
import java.net.URLDecoder
import java.net.URLEncoder
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

data class Invoice(
    val id: String,
    val address: String,
    val addressIndex: Int,
    val amountAtomic: Long,
    val note: String,
    val createdAt: Long,
    val status: String = "open",
    val paidAmountAtomic: Long = 0,
    val paidTxId: String = "",
    val paidAt: Long = 0,
)

data class Node(
    val id: String,
    val name: String,
    val host: String,
    val port: Int,
    val onion: Boolean = false,
) {
    // Port 443 nodes serve Monero RPC over TLS.
    val url: String get() = if (port == 443) "https://$host:$port" else "http://$host:$port"
    val address: String get() = "$host:$port"
}

object DefaultNodes {
    val curated: List<Node> = listOf(
        Node("unredacted", "Unredacted (clearnet)", "xmr.unredacted.org", 18089),
        Node("monerodevs", "Monero Devs (clearnet)", "node.monerodevs.org", 18089),
        Node("seth", "Seth for Privacy (clearnet)", "node.sethforprivacy.com", 18089),
        Node("cake", "Cake Wallet (clearnet)", "xmr-node.cakewallet.com", 18081),
        Node("moneroworld", "MoneroWorld (clearnet)", "node.moneroworld.com", 18089),
        Node("stormycloud", "StormyCloud (clearnet)", "xmr.stormycloud.org", 18089),
        Node("saxemberg", "Saxemberg (clearnet)", "xmr.saxemberg.com", 18089),
        Node("cryptostorm", "Cryptostorm (clearnet)", "xmr.cryptostorm.is", 18081),
        Node("rucknium", "Rucknium (clearnet)", "rucknium.me", 18081),
        Node("boldsuck", "Boldsuck (clearnet)", "xmr-de.boldsuck.org", 18081),
        Node("cake-onion", "Cake Wallet (onion)", "cakexmrl7bonq7ovjka5kuwuyd3f7qnkz6z6s6dmsy3uckwra7bvggyd.onion", 18081, true),
        Node("unredacted-onion", "Unredacted (onion)", "fz2lbxvjob6ifeonngaep2xvf2ypxjjn23i3ncblcxjreovev56ubyyd.onion", 18089, true),
        Node("stormycloud-onion", "StormyCloud (onion)", "a6orjo6aiotog3njppja5jwnd3rexzfjiejxnojvw74p3kma45fundid.onion", 18089, true),
        Node("seth-onion", "Seth for Privacy (onion)", "sfprpc5klzs5vyitq2mrooicgk2wcs5ho2nm3niqduvzn5o6ylaslaqd.onion", 18089, true),
        Node("plowsof-onion", "plowsof (onion)", "plowsof3t5hogddwabaeiyrno25efmzfxyro2vligremt7sxpsclfaid.onion", 18089, true),
        Node("boldsuck-onion", "Boldsuck (onion)", "i4jsfwmw22yjzzmzkoc7aahiaqlyhnykn5wxel43u3o5ibz2k4275jqd.onion", 18081, true),
    )
    val default: Node get() = curated.first()
}

data class ParsedPayment(val address: String, val amountAtomic: Long?, val note: String)

private val XMR_PATTERN = Regex("^\\d+(\\.\\d{1,12})?$")

/** Strictly parses a decimal XMR string into atomic units (1 XMR = 10^12). */
fun parseXmrToAtomic(input: String): Long? {
    val text = input.trim().replace(",", "")
    if (!XMR_PATTERN.matches(text)) return null
    return try {
        val value = BigDecimal(text)
        if (value.signum() < 0) return null
        value.setScale(12, RoundingMode.UNNECESSARY).movePointRight(12).longValueExact()
    } catch (_: ArithmeticException) {
        null
    } catch (_: NumberFormatException) {
        null
    }
}

/** Full-precision XMR amount with trailing zeros trimmed. */
fun formatXmr(atomic: Long): String {
    if (atomic == 0L) return "0"
    return BigDecimal.valueOf(atomic, 12).stripTrailingZeros().toPlainString()
}

/** Short display amount (up to 6 decimals, never rounds up). */
fun formatXmrShort(atomic: Long, decimals: Int = 6): String {
    if (atomic == 0L) return "0"
    val value = BigDecimal.valueOf(atomic, 12)
    val truncated = value.setScale(decimals, RoundingMode.DOWN).stripTrailingZeros()
    if (truncated.signum() == 0) return "<0.${"0".repeat(decimals - 1)}1"
    return truncated.toPlainString()
}

fun parsePaymentInput(raw: String): ParsedPayment {
    val text = raw.trim()
    if (!text.startsWith("monero:", ignoreCase = true)) {
        return ParsedPayment(text, null, "")
    }
    val body = text.substring("monero:".length).trim().trimEnd('/')
    val queryIndex = body.indexOf('?')
    val address = (if (queryIndex >= 0) body.substring(0, queryIndex) else body).trim()
    var amount: Long? = null
    var note = ""
    if (queryIndex >= 0) {
        for (pair in body.substring(queryIndex + 1).split('&')) {
            val eq = pair.indexOf('=')
            if (eq <= 0) continue
            val key = URLDecoder.decode(pair.substring(0, eq), "UTF-8")
            val value = URLDecoder.decode(pair.substring(eq + 1), "UTF-8")
            when (key) {
                "tx_amount" -> amount = parseXmrToAtomic(value)
                "recipient_name", "tx_description" -> if (note.isEmpty()) note = value
            }
        }
    }
    return ParsedPayment(address, amount, note)
}

/** Returns an error message, or null when the address is a valid mainnet address. */
fun validateMainnetAddress(address: String): String? {
    val text = address.trim()
    if (text.isEmpty()) return "Enter a recipient address"
    return try {
        val parsed = PublicAddress.parse(text)
        if (parsed.network != MoneroNetwork.Mainnet) {
            "This address is not for Monero mainnet"
        } else {
            null
        }
    } catch (_: NotImplementedError) {
        "Integrated addresses are not supported; use the standard address"
    } catch (_: Throwable) {
        "That does not look like a valid Monero address"
    }
}

fun buildMoneroUri(address: String, amountAtomic: Long? = null, note: String = ""): String {
    val params = mutableListOf<String>()
    if (amountAtomic != null && amountAtomic > 0) {
        params.add("tx_amount=${formatXmr(amountAtomic)}")
    }
    if (note.isNotBlank()) {
        params.add("recipient_name=${URLEncoder.encode(note.trim(), "UTF-8").replace("+", "%20")}")
    }
    return if (params.isEmpty()) address else "monero:$address?${params.joinToString("&")}"
}

private val DATE_FORMAT: DateTimeFormatter =
    DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm").withZone(ZoneId.systemDefault())

fun formatTimestamp(epochMillis: Long): String =
    if (epochMillis <= 0L) "—" else DATE_FORMAT.format(Instant.ofEpochMilli(epochMillis))

fun formatInstant(instant: Instant?): String =
    instant?.let { DATE_FORMAT.format(it) } ?: "Pending"

fun shortAddress(address: String, head: Int = 10, tail: Int = 8): String =
    if (address.length <= head + tail + 1) address else "${address.take(head)}…${address.takeLast(tail)}"
