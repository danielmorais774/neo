"""Limites serializáveis: o core lê neo.toml e o servidor recebe os mesmos."""
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields


@dataclass
class DeliveryConfig:
    recusas_validacao_max: int = 2
    portao_max_recusas: int = 3
    portao_passos_extras: int = 8
    portao_nao_vistas_max: int = 2
    evidencia_max_tentativas: int = 2
    leituras_max: int = 64
    leituras_validade_s: int = 180
    protocolo_max_tentativas: int = 2
    redacao_max_reescritas: int = 1
    material_max_chars: int = 12000
    cobertura_ordem_min_blocos: int = 5
    rodadas_sem_avanco_max: int = 0
    limpar_restricoes: bool = True

    @classmethod
    def from_settings(cls, settings: Mapping[str, object]) -> "DeliveryConfig":
        """Consome só as opções de entrega usadas pelos adaptadores de navegador."""
        return cls(**{field.name: settings[field.name] for field in fields(cls) if field.name in settings})

    def dict(self):
        return asdict(self)
