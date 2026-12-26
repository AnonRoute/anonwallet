package org.anonwallet.android

import kotlinx.coroutines.runBlocking
import org.anonwallet.android.core.Crypto
import org.anonwallet.android.core.EncryptedWalletDataStore
import org.anonwallet.android.core.Invoice
import org.anonwallet.android.core.VaultData
import org.anonwallet.android.core.VaultStore
import org.anonwallet.android.core.buildMoneroUri
import org.anonwallet.android.core.formatXmr
import org.anonwallet.android.core.parsePaymentInput
import org.anonwallet.android.core.parseXmrToAtomic
import org.anonwallet.android.core.validateMainnetAddress
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class CoreLogicTest {

    @Test
    fun amountsParseStrictly() {
        assertEquals(1_000_000_000_000L, parseXmrToAtomic("1"))
        assertEquals(500_000_000_000L, parseXmrToAtomic("0.5"))
        assertEquals(1L, parseXmrToAtomic("0.000000000001"))
        assertEquals(0L, parseXmrToAtomic("0"))
        assertNull(parseXmrToAtomic(""))
        assertNull(parseXmrToAtomic("-1"))
        assertNull(parseXmrToAtomic("0.0000000000001"))
        assertNull(parseXmrToAtomic("1e3"))
        assertNull(parseXmrToAtomic("abc"))
        assertNull(parseXmrToAtomic("1.2.3"))
        assertEquals("1.5", formatXmr(1_500_000_000_000L))
        assertEquals("0.000000000001", formatXmr(1L))
        assertEquals("0", formatXmr(0L))
    }

    @Test
    fun moneroUriRoundTrip() {
        val address = "44AFFq5kSiGBoZ4NMDwYtN18obc8AemS33DBLWs3H7otXft3XjrpDtQGv7SqSsaBYBb98uNbr2VBBEt7f2wfn3RVGQBEP3A"
        val uri = buildMoneroUri(address, 250_000_000_000L, "Coffee & cake")
        assertTrue(uri.startsWith("monero:$address?tx_amount=0.25"))
        val parsed = parsePaymentInput(uri)
        assertEquals(address, parsed.address)
        assertEquals(250_000_000_000L, parsed.amountAtomic)
        assertEquals("Coffee & cake", parsed.note)
        assertNull(validateMainnetAddress(parsed.address))
    }

    @Test
    fun invalidAddressesRejected() {
        assertNotNull(validateMainnetAddress(""))
        assertNotNull(validateMainnetAddress("not-an-address"))
        assertNotNull(validateMainnetAddress("44AFFq5kSiGBoZ4NMDwYtN18obc8AemS33DBLWs3H7otXft3XjrpDtQGv7SqSsaBYBb98uNbr2VBBEt7f2wfn3RVGQBEP3"))
    }

    @Test
    fun encryptionRoundTripAndWrongKeyFails() {
        val key = Crypto.deriveKey("correct horse battery".toCharArray(), Crypto.randomBytes(16), 1000)
        val nonce = Crypto.randomBytes(Crypto.NONCE_SIZE)
        val plain = "secret wallet data".toByteArray()
        val ct = Crypto.encrypt(key, nonce, plain, "AWM1".toByteArray())
        assertTrue(Crypto.decrypt(key, nonce, ct, "AWM1".toByteArray()).contentEquals(plain))
        val wrong = Crypto.deriveKey("wrong password".toCharArray(), Crypto.randomBytes(16), 1000)
        var failed = false
        try {
            Crypto.decrypt(wrong, nonce, ct, "AWM1".toByteArray())
        } catch (_: Exception) {
            failed = true
        }
        assertTrue(failed)
    }

    @Test
    fun encryptedWalletStoreRoundTrip() = runBlocking<Unit> {
        val dir = Files.createTempDirectory("anonwallet-test").toFile()
        val salt = Crypto.randomBytes(Crypto.SALT_SIZE)
        var key: ByteArray? = Crypto.deriveKey("passw0rd-long".toCharArray(), salt, 1000)
        val file = File(dir, "wallet.dat")
        val store = EncryptedWalletDataStore(file, salt, { key }, newFile = true)
        store.save({ out -> out.write("WALLETDATA".toByteArray()) }, overwrite = true)
        assertTrue(file.exists())
        val raw = file.readBytes()
        assertFalse(String(raw, Charsets.ISO_8859_1).contains("WALLETDATA"))
        val loaded = store.load().use { it.readBytes() }
        assertEquals("WALLETDATA", String(loaded))
        // locked: key gone -> load fails
        key = null
        var failed = false
        try {
            store.load()
        } catch (_: Exception) {
            failed = true
        }
        assertTrue(failed)
        dir.deleteRecursively()
    }

    @Test
    fun vaultRoundTripAndWrongPassword() {
        val dir = Files.createTempDirectory("anonwallet-vault").toFile()
        val store = VaultStore(dir)
        val salt = Crypto.randomBytes(Crypto.SALT_SIZE)
        val key = Crypto.deriveKey("a-strong-password".toCharArray(), salt)
        val data = VaultData(
            verified = true,
            seed = "word1 word2 word3",
            invoices = mutableListOf(
                Invoice("abc123", "8xyz", 1, 500_000_000_000L, "Test", 1234567890L, "paid", 500_000_000_000L, "txid", 1234567999L)
            ),
            labels = mutableMapOf("8xyz" to "invoice-abc123"),
        )
        store.write(salt, key, data)
        // Create matching wallet file so exists() is true for the test
        store.walletFile.writeBytes(byteArrayOf(1, 2, 3))
        assertTrue(store.exists())

        val loaded = store.unlock("a-strong-password".toCharArray())
        assertNotNull(loaded)
        assertTrue(loaded!!.data.verified)
        assertEquals("word1 word2 word3", loaded.data.seed)
        assertEquals(1, loaded.data.invoices.size)
        assertEquals("paid", loaded.data.invoices[0].status)
        assertEquals(500_000_000_000L, loaded.data.invoices[0].amountAtomic)
        assertEquals("invoice-abc123", loaded.data.labels["8xyz"])
        assertNull(store.unlock("wrong-password".toCharArray()))
        assertTrue(store.verifyPassword("a-strong-password".toCharArray(), salt, loaded.key))
        assertFalse(store.verifyPassword("wrong-password".toCharArray(), salt, loaded.key))
        dir.deleteRecursively()
    }
}
