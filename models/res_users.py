# -*- coding: utf-8 -*-
from odoo import models, fields, api
import xmlrpc.client

class ResUser(models.Model):
    _inherit = 'res.users'
    
    old_id = fields.Integer(string="Antiguo ID", copy=False, readonly=True)

    def get_users(self):
        """Obtener usuarios desde Odoo 15 y crearlos en esta base de datos si no existen"""
        try:
            # Usuarios ya migrados
            existing_ids = self.env['res.users'].search([('old_id', '!=', False)]).mapped('old_id')

            company = self.env.company
            if not all([company.link, company.username, company.password, company.db]):
                raise models.ValidationError("Complete todos los datos de conexión: Link, Base de datos, Usuario y Contraseña")

            # Preparar URL
            link = company.link
            if not link.startswith(('http://', 'https://')):
                link = 'http://' + link

            # Autenticación
            common = xmlrpc.client.ServerProxy(f'{link}/xmlrpc/2/common')
            uid = common.authenticate(company.db, company.username, company.password, {})
            if not uid:
                raise models.ValidationError("Error de autenticación: Verifique usuario y contraseña")

            # Conexión a objetos
            models_proxy = xmlrpc.client.ServerProxy(f'{link}/xmlrpc/2/object')

            # Buscar usuarios no existentes en la versión actual
            domain = [('id', 'not in', existing_ids)] if existing_ids else []
            fields_to_get = ['id', 'name', 'login', 'email', 'phone', 'mobile', 'active', 'company_ids', 'company_id']

            users_v15 = models_proxy.execute_kw(
                company.db, uid, company.password,
                'res.users', 'search_read',
                [domain],
                {'fields': fields_to_get}
            )

            created_count, error_count = 0, 0

            for user_v15 in users_v15:
                try:
                    print(f"Procesando usuario {user_v15.get('name')} (ID antiguo: {user_v15.get('id')})")

                    # Verificar si ya existe un usuario con el mismo login
                    existing_user = self.env['res.users'].search([
                        '|', ('old_id', '=', user_v15['id']),
                        ('login', '=', user_v15['login'])
                    ], limit=1)

                    if existing_user:
                        print(f"   ⚠️ Usuario {user_v15['login']} ya existe, saltando.")
                        continue

                    # Crear usuario nuevo
                    vals = {
                        'old_id': user_v15['id'],
                        'name': user_v15.get('name', 'Sin Nombre'),
                        'login': user_v15.get('login', f"user_{user_v15['id']}@temp.com"),
                        'email': user_v15.get('email', f"user_{user_v15['id']}@temp.com"),
                        'phone': user_v15.get('phone'),
                        'mobile': user_v15.get('mobile'),
                        'active': user_v15.get('active', True),
                        'company_id': self.env.company.id,
                        'company_ids': [(6, 0, [self.env.company.id])]
                    }

                    new_user = self.env['res.users'].sudo().create(vals)
                    self.env.cr.commit()
                    created_count += 1
                    print(f"✅ Usuario creado: {new_user.name} ({new_user.login})")

                except Exception as user_error:
                    error_count += 1
                    self.env.cr.rollback()
                    print(f"❌ Error creando usuario {user_v15.get('name', 'Sin nombre')}: {user_error}")
                    continue

            # Resultado final
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Importación completada',
                    'message': f'Se importaron {created_count} usuarios. Errores: {error_count}',
                    'type': 'success' if error_count == 0 else 'warning',
                    'sticky': True,
                }
            }

        except xmlrpc.client.ProtocolError as e:
            raise models.ValidationError(f"Error de conexión: {e.errmsg}")
        except xmlrpc.client.Fault as e:
            raise models.ValidationError(f"Error del servidor Odoo 15: {e.faultString}")
        except Exception as e:
            raise models.ValidationError(f"Error general al importar usuarios: {str(e)}")
