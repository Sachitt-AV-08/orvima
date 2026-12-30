plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "in.orvima.daemon"
    compileSdk = 35

    defaultConfig {
        applicationId = "in.orvima.daemon"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") } // the voice engine is large, and nearly every phone is the first
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    packaging { jniLibs.useLegacyPackaging = true } // kept small in the file, unpacked when installed

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.20.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("androidx.media3:media3-exoplayer:1.4.1") // plays music (Apache 2.0)
    implementation("androidx.media3:media3-exoplayer-hls:1.4.1") // some radio stations come in pieces
    implementation("androidx.media3:media3-session:1.4.1") // lock screen and notification buttons
    implementation("com.microsoft.onnxruntime:onnxruntime-android:1.23.0") // runs Orvima's voice on the phone (MIT)
    implementation("com.google.android.gms:play-services-code-scanner:16.1.0") // reads the link code, without the camera permission
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303") // Android's own is only a shell in tests on a computer
}
