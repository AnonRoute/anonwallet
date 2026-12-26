package org.anonwallet.android.core

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import im.molly.monero.sdk.WalletDataStore
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec

/** Password-based encryption primitives (PBKDF2-HMAC-SHA256 + AES-256-GCM). */
object Crypto {
    const val PBKDF2_ITERATIONS = 210_000
    const val SALT_SIZE = 16
    const val NONCE_SIZE = 12
    const val KEY_SIZE = 32

    private val random = SecureRandom()

    fun randomBytes(count: Int): ByteArray = ByteArray(count).also { random.nextBytes(it) }

    fun deriveKey(password: CharArray, salt: ByteArray, iterations: Int = PBKDF2_ITERATIONS): ByteArray {
        val spec = PBEKeySpec(password, salt, iterations, KEY_SIZE * 8)
        try {
            return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        } finally {
            spec.clearPassword()
        }
    }

    fun encrypt(key: ByteArray, nonce: ByteArray, plaintext: ByteArray, aad: ByteArray? = null): ByteArray {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
        if (aad != null) cipher.updateAAD(aad)
        return cipher.doFinal(plaintext)
    }

    /** Throws AEADBadTagException when the key is wrong or the data was modified. */
    fun decrypt(key: ByteArray, nonce: ByteArray, ciphertext: ByteArray, aad: ByteArray? = null): ByteArray {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
        if (aad != null) cipher.updateAAD(aad)
        return cipher.doFinal(ciphertext)
    }

    fun wipe(vararg arrays: ByteArray?) {
        for (array in arrays) {
            if (array != null) array.fill(0)
        }
    }

    fun constantTimeEquals(a: ByteArray, b: ByteArray): Boolean = MessageDigest.isEqual(a, b)
}

internal fun packEncrypted(magic: ByteArray, salt: ByteArray, nonce: ByteArray, ciphertext: ByteArray): ByteArray {
    val out = ByteArrayOutputStream(4 + salt.size + nonce.size + ciphertext.size)
    out.write(magic)
    out.write(salt)
    out.write(nonce)
    out.write(ciphertext)
    return out.toByteArray()
}

internal data class EncryptedBlob(val magic: ByteArray, val salt: ByteArray, val nonce: ByteArray, val ciphertext: ByteArray)

internal fun unpackEncrypted(blob: ByteArray): EncryptedBlob {
    val header = 4 + Crypto.SALT_SIZE + Crypto.NONCE_SIZE
    if (blob.size < header + 16) throw IOException("Encrypted file is too short")
    val magic = blob.copyOfRange(0, 4)
    val salt = blob.copyOfRange(4, 4 + Crypto.SALT_SIZE)
    val nonce = blob.copyOfRange(4 + Crypto.SALT_SIZE, header)
    val ciphertext = blob.copyOfRange(header, blob.size)
    return EncryptedBlob(magic, salt, nonce, ciphertext)
}

/**
 * Encrypts the SDK wallet file at rest. The key is derived from the user's
 * password and lives only in memory while the wallet is unlocked.
 */
class EncryptedWalletDataStore(
    private val file: File,
    private val salt: ByteArray,
    private val keyProvider: () -> ByteArray?,
    newFile: Boolean = false,
) : WalletDataStore {

    private val mutex = Mutex()

    init {
        val parent = file.parentFile
        if (parent != null && !parent.exists() && !parent.mkdirs()) {
            throw IOException("Cannot create wallet directory: ${parent.path}")
        }
        if (newFile && file.exists()) {
            throw IOException("Wallet file already exists: ${file.name}")
        }
    }

    override suspend fun load(): InputStream = withContext(Dispatchers.IO) {
        if (!file.exists()) throw IOException("Wallet file not found")
        val key = keyProvider() ?: throw IOException("Wallet is locked")
        val blob = unpackEncrypted(file.readBytes())
        if (blob.magic.contentEquals(MAGIC_WALLET).not()) throw IOException("Unsupported wallet file format")
        if (!blob.salt.contentEquals(salt)) throw IOException("Wallet salt mismatch")
        val plain = Crypto.decrypt(key, blob.nonce, blob.ciphertext, MAGIC_WALLET)
        ByteArrayInputStream(plain)
    }

    override suspend fun save(writer: (OutputStream) -> Unit, overwrite: Boolean) = withContext(Dispatchers.IO) {
        mutex.withLock {
            if (!overwrite && file.exists()) throw IOException("Wallet file already exists")
            val key = keyProvider() ?: throw IOException("Wallet is locked")
            val plainBuffer = ByteArrayOutputStream()
            writer(plainBuffer)
            val plain = plainBuffer.toByteArray()
            val nonce = Crypto.randomBytes(Crypto.NONCE_SIZE)
            val ciphertext = Crypto.encrypt(key, nonce, plain, MAGIC_WALLET)
            val blob = packEncrypted(MAGIC_WALLET, salt, nonce, ciphertext)
            val tmp = File(file.parentFile, file.name + ".tmp")
            tmp.writeBytes(blob)
            if (!tmp.renameTo(file)) {
                file.writeBytes(blob)
                tmp.delete()
            }
            plain.fill(0)
            ciphertext.fill(0)
        }
    }

    companion object {
        private val MAGIC_WALLET = "AWM1".toByteArray(Charsets.US_ASCII)
    }
}

data class VaultData(
    var verified: Boolean = false,
    var seed: String = "",
    val invoices: MutableList<Invoice> = mutableListOf(),
    val labels: MutableMap<String, String> = mutableMapOf(),
) {
    fun toJson(): String = org.json.JSONObject().apply {
        put("verified", verified)
        put("seed", seed)
        val list = org.json.JSONArray()
        for (invoice in invoices) {
            list.put(org.json.JSONObject().apply {
                put("id", invoice.id)
                put("address", invoice.address)
                put("addressIndex", invoice.addressIndex)
                put("amountAtomic", invoice.amountAtomic)
                put("note", invoice.note)
                put("createdAt", invoice.createdAt)
                put("status", invoice.status)
                put("paidAmountAtomic", invoice.paidAmountAtomic)
                put("paidTxId", invoice.paidTxId)
                put("paidAt", invoice.paidAt)
            })
        }
        put("invoices", list)
        put("labels", org.json.JSONObject(labels as Map<*, *>))
    }.toString()

    companion object {
        fun fromJson(text: String): VaultData {
            val root = org.json.JSONObject(text)
            val data = VaultData(
                verified = root.optBoolean("verified", false),
                seed = root.optString("seed", ""),
            )
            val list = root.optJSONArray("invoices")
            if (list != null) {
                for (index in 0 until list.length()) {
                    val item = list.optJSONObject(index) ?: continue
                    data.invoices.add(
                        Invoice(
                            id = item.optString("id"),
                            address = item.optString("address"),
                            addressIndex = item.optInt("addressIndex"),
                            amountAtomic = item.optLong("amountAtomic"),
                            note = item.optString("note"),
                            createdAt = item.optLong("createdAt"),
                            status = item.optString("status", "open"),
                            paidAmountAtomic = item.optLong("paidAmountAtomic"),
                            paidTxId = item.optString("paidTxId"),
                            paidAt = item.optLong("paidAt"),
                        )
                    )
                }
            }
            val labels = root.optJSONObject("labels")
            if (labels != null) {
                for (key in labels.keys()) {
                    data.labels[key] = labels.optString(key)
                }
            }
            return data
        }
    }
}

data class LoadedVault(val salt: ByteArray, val key: ByteArray, val data: VaultData)

/** Encrypted vault metadata (verified flag, subaddress labels, invoices). */
class VaultStore(private val directory: File) {
    val vaultFile = File(directory, "vault.enc")
    val walletFile = File(directory, "wallet.dat")

    fun exists(): Boolean = vaultFile.exists() && walletFile.exists()

    fun readSalt(): ByteArray? {
        if (!vaultFile.exists()) return null
        return try {
            val blob = unpackEncrypted(vaultFile.readBytes())
            if (blob.magic.contentEquals(MAGIC_VAULT)) blob.salt else null
        } catch (_: Exception) {
            null
        }
    }

    fun write(salt: ByteArray, key: ByteArray, data: VaultData) {
        if (!directory.exists()) directory.mkdirs()
        val nonce = Crypto.randomBytes(Crypto.NONCE_SIZE)
        val plain = data.toJson().toByteArray(Charsets.UTF_8)
        val ciphertext = Crypto.encrypt(key, nonce, plain, MAGIC_VAULT)
        val blob = packEncrypted(MAGIC_VAULT, salt, nonce, ciphertext)
        val tmp = File(directory, "vault.enc.tmp")
        tmp.writeBytes(blob)
        if (!tmp.renameTo(vaultFile)) {
            vaultFile.writeBytes(blob)
            tmp.delete()
        }
        plain.fill(0)
    }

    /** Returns null when the password is wrong or the vault is corrupt. */
    fun unlock(password: CharArray): LoadedVault? {
        if (!vaultFile.exists()) return null
        return try {
            val blob = unpackEncrypted(vaultFile.readBytes())
            if (!blob.magic.contentEquals(MAGIC_VAULT)) return null
            val key = Crypto.deriveKey(password, blob.salt)
            val plain = try {
                Crypto.decrypt(key, blob.nonce, blob.ciphertext, MAGIC_VAULT)
            } catch (_: Exception) {
                Crypto.wipe(key)
                return null
            }
            val data = VaultData.fromJson(String(plain, Charsets.UTF_8))
            plain.fill(0)
            LoadedVault(blob.salt, key, data)
        } catch (_: Exception) {
            null
        }
    }

    fun verifyPassword(password: CharArray, salt: ByteArray, expectedKey: ByteArray): Boolean {
        val candidate = Crypto.deriveKey(password, salt)
        val ok = Crypto.constantTimeEquals(candidate, expectedKey)
        Crypto.wipe(candidate)
        return ok
    }

    companion object {
        private val MAGIC_VAULT = "AWV1".toByteArray(Charsets.US_ASCII)
    }
}
