package com.chaddifunbank.android.features.profile

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.ui.components.CfbButton
import com.chaddifunbank.android.ui.components.CfbTextField
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.components.SectionTitle
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch
import java.io.File

@Composable
fun ProfileScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val state = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    val user = state.user
    val context = LocalContext.current
    var username by remember { mutableStateOf(user?.username ?: "") }
    var email by remember { mutableStateOf(user?.email ?: "") }
    var phone by remember { mutableStateOf(user?.phone ?: "") }
    var address by remember { mutableStateOf(user?.address ?: "") }
    var currentPassword by remember { mutableStateOf("") }
    var newPassword by remember { mutableStateOf("") }
    var confirmPassword by remember { mutableStateOf("") }
    var message by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var photoBusy by remember { mutableStateOf(false) }
    val photoPicker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) {
            scope.launch {
                photoBusy = true
                runCatching {
                    val file = File(context.cacheDir, "profile-photo-${System.currentTimeMillis()}.jpg")
                    context.contentResolver.openInputStream(uri)?.use { input ->
                        file.outputStream().use { output -> input.copyTo(output) }
                    } ?: error("Could not read photo")
                    viewModel.repository.uploadProfilePhoto(file)
                }.onSuccess {
                    message = "Profile photo updated"
                    viewModel.refreshUser()
                }.onFailure { error = it.message }
                photoBusy = false
            }
        }
    }

    LaunchedEffect(user?.id) {
        username = user?.username ?: ""
        email = user?.email ?: ""
        phone = user?.phone ?: ""
        address = user?.address ?: ""
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Profile", onBack = onBack)
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        ) {
            if (user?.mustChangePassword == true) {
                Card(colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.errorContainer
                ), shape = RoundedCornerShape(16.dp)) {
                    Text("Replace your temporary password before using the bank.",
                        modifier = Modifier.padding(14.dp),
                        color = MaterialTheme.colorScheme.onErrorContainer)
                }
                Spacer(Modifier.height(10.dp))
            }
            SectionTitle("Personal details")
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                shape = RoundedCornerShape(18.dp)) {
                Column(Modifier.padding(16.dp)) {
                    CfbTextField(username, { username = it }, "Username")
                    Spacer(Modifier.height(8.dp))
                    CfbTextField(email, { email = it }, "Email", keyboardType = KeyboardType.Email)
                    Spacer(Modifier.height(8.dp))
                    CfbTextField(phone, { phone = it }, "Phone", keyboardType = KeyboardType.Phone)
                    Spacer(Modifier.height(8.dp))
                    CfbTextField(address, { address = it }, "Address", singleLine = false)
                    Spacer(Modifier.height(10.dp))
                    CfbButton("Upload profile photo", { photoPicker.launch("image/*") },
                        loading = photoBusy)
                    Spacer(Modifier.height(8.dp))
                    CfbButton("Save profile", {
                        scope.launch {
                            runCatching {
                                viewModel.repository.updateProfile(username, email, phone, address)
                            }.onSuccess {
                                message = "Profile updated"
                                viewModel.refreshUser()
                            }.onFailure { error = it.message }
                        }
                    })
                }
            }
            Spacer(Modifier.height(16.dp))
            SectionTitle("Change password")
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                shape = RoundedCornerShape(18.dp)) {
                Column(Modifier.padding(16.dp)) {
                    CfbTextField(currentPassword, { currentPassword = it }, "Current password",
                        password = true)
                    Spacer(Modifier.height(8.dp))
                    CfbTextField(newPassword, { newPassword = it }, "New password (8+)",
                        password = true)
                    Spacer(Modifier.height(8.dp))
                    CfbTextField(confirmPassword, { confirmPassword = it }, "Confirm new password",
                        password = true)
                    Spacer(Modifier.height(10.dp))
                    CfbButton("Change password", {
                        scope.launch {
                            runCatching {
                                viewModel.repository.changePassword(
                                    currentPassword, newPassword, confirmPassword
                                )
                            }.onSuccess {
                                message = "Password changed"
                                currentPassword = ""
                                newPassword = ""
                                confirmPassword = ""
                                viewModel.refreshUser()
                            }.onFailure { error = it.message }
                        }
                    }, enabled = newPassword.length >= 8 && newPassword == confirmPassword)
                }
            }
            Spacer(Modifier.height(12.dp))
            message?.let { Text(it, color = CfbMint) }
            error?.let { ErrorBanner(it, onDismiss = { error = null }) }
            Spacer(Modifier.height(24.dp))
        }
    }
}
